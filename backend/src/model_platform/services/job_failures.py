"""训练作业失败原因分类与聚合。

失败原因只来自作业本身已有的数据：Worker 结案时写入的 ``Job.error``
自由文本与 ``Job.result`` 里的 ``failure_code``/``failure_stage``，不新增
表结构、不改写历史记录。分类口径固定如下，优先级从高到低：

1. ``result.failure_code``（Worker 明确上报的错误码）；
2. ``result.failure_stage``（失败阶段，如产物上传）；
3. ``error`` 文本关键字匹配；
4. 以上都没有且 ``error`` 为空：未记录原因（空错误兜底）；
5. 以上都没有但 ``error`` 非空：未分类。
"""
from sqlalchemy import case, func, or_, select

from ..database import aware
from ..job_models import Execution, Job

# Worker 结案时上报的 failure_code -> 错误类型。
CODE_TYPES = {
    "OUT_OF_MEMORY": ("out_of_memory", "显存不足"),
    "RUNTIME_ERROR": ("runtime_error", "运行异常"),
    "INPUT_ERROR": ("input_error", "输入数据错误"),
    "STORAGE_LIMIT": ("storage_limit", "存储空间不足"),
    "GROUP_STORAGE_LIMIT": ("storage_limit", "存储空间不足"),
    "FILE_TOO_LARGE": ("file_too_large", "文件过大"),
    "INVALID_ARTIFACT": ("invalid_artifact", "产物无效"),
    "FILE_NOT_READY": ("input_missing", "输入缺失"),
    "MODEL_NOT_READY": ("input_missing", "输入缺失"),
    "LAUNCH_UNCONFIRMED": ("worker_error", "节点异常"),
}

# Worker 结案时上报的 failure_stage -> 错误类型。
STAGE_TYPES = {
    "artifact_upload": ("artifact_upload", "产物上传失败"),
    "training": ("runtime_error", "运行异常"),
    "evaluation": ("runtime_error", "运行异常"),
}

# error 文本关键字（小写匹配）-> 错误类型，按顺序命中第一条。
TEXT_TYPES = [
    (("out of memory", "显存不足", "cuda out of memory"), ("out_of_memory", "显存不足")),
    (("cuda", "gpu"), ("gpu_error", "GPU 异常")),
    (("timeout", "timed out", "超时"), ("timeout", "执行超时")),
    (("connection", "连接失败", "连接超时", "连接被拒绝"), ("connection_error", "连接失败")),
    (("permission", "权限"), ("permission_error", "权限不足")),
    (("no space", "磁盘空间", "disk full", "磁盘已满"), ("disk_full", "磁盘空间不足")),
    (("子进程", "worker", "节点"), ("worker_error", "节点异常")),
    (("数据", "样本", "标签", "dataset"), ("input_error", "输入数据错误")),
]

EMPTY_TYPE = ("empty_error", "未记录原因")
UNKNOWN_TYPE = ("unclassified", "未分类")

# 全部已知错误类型代码：code/stage/文本关键字三路口径的并集 + 两个兜底类型。
# 作业列表 failure_type 与失败聚合 error_type 只接受这里的取值，未知取值 422。
KNOWN_ERROR_TYPES = frozenset(
    {code for code, _ in CODE_TYPES.values()}
    | {code for code, _ in STAGE_TYPES.values()}
    | {code for _, (code, _) in TEXT_TYPES}
    | {EMPTY_TYPE[0], UNKNOWN_TYPE[0]})

# 错误类型代码 -> 中文标签：三路口径的标签一致（同代码在 code/stage/文本三处
# 的标签相同，见 24-5 种子对照），供 SQL 聚合后直接取标签，不再逐行分类。
ERROR_TYPE_LABELS = {}
for _mapping in (CODE_TYPES, STAGE_TYPES):
    for _code, (_type, _label) in _mapping.items():
        ERROR_TYPE_LABELS.setdefault(_type, _label)
for _keywords, (_type, _label) in TEXT_TYPES:
    ERROR_TYPE_LABELS.setdefault(_type, _label)
ERROR_TYPE_LABELS.setdefault(EMPTY_TYPE[0], EMPTY_TYPE[1])
ERROR_TYPE_LABELS.setdefault(UNKNOWN_TYPE[0], UNKNOWN_TYPE[1])


def is_known_error_type(error_type):
    """failure_type/error_type 取值是否在已知错误类型清单内。"""
    return isinstance(error_type, str) and error_type in KNOWN_ERROR_TYPES


def mock_condition(mock):
    """按 ``result.mock`` 筛选作业的 SQL 条件（stage 45-2）。

    ``mock=True`` 只取演示作业（``result.mock`` 为真）；``mock=False`` 只取
    非演示作业——无 ``mock`` 标记、``result`` 为空或为 NULL 的作业都算非演示。
    JSON 布尔经 ``as_boolean()`` 取值：SQLite 编译为
    ``CAST(JSON_EXTRACT(result, '$.mock') AS BOOLEAN)``，PostgreSQL 编译为
    ``CAST(result ->> 'mock' AS BOOLEAN)``，双口径已核对。"""
    flag = Job.result["mock"].as_boolean()
    return flag == True if mock else (flag == False) | flag.is_(None)


# mock 失败作业单独分组的伪类型与中文标签（stage 45-3）：不是真实错误类型，
# 只在 failure_summary 的响应里以 mock_group 出现，分组条点击进
# mock=true 的失败筛选；与 45-1 作业详情页的“演示数据”徽标同一文案。
MOCK_GROUP_TYPE = "mock"
MOCK_GROUP_LABEL = "演示数据"


# SQL 的 trim() 只认显式给出的空白字符：这里列出 Python str.strip() 会去掉
# 的全部空白字符（stage 30-3，29-3 残留），与 chr(c).isspace() 为真的字符
# 集逐一对应，测试里钉住该对应关系，避免两边口径再错位：
# ASCII 空白 \t\n\v\f\r 与空格、分隔符 \x1c–\x1f、下一行 \x85、不换行空格
# \xa0、Ogham 空格 \u1680、\u2000–\u200a 各式空格、行/段分隔符 \u2028\u2029、
# 窄不换行空格 \u202f、数学空格 \u205f、全角空格 \u3000。
# SQLite 的 trim(X, Y) 与 PostgreSQL 的 trim(X, Y) 均按字符集从两端去掉
# Y 中的字符，两种方言下行为一致。
_SQL_STRIP_CHARS = (
    " \t\n\r\x0b\x0c\x1c\x1d\x1e\x1f\x85\xa0\u1680"
    "\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u2028\u2029\u202f\u205f\u3000"
)


def _like_escape(keyword):
    """LIKE 模式转义：关键字本身不含 %/_/\\，仍做防御性转义，避免后续加关键
    字时把通配符带进模式。"""
    return keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def classify_failure_sql():
    """classify_failure 的 SQL 等价表达式：按同一固定口径在数据库里算出错误
    类型代码（code > stage > 空错误 > 文本关键字 > 未分类），供作业列表接口
    直接在 WHERE 里按目标类型过滤，计数与分页都在数据库里完成，不再把全部
    候选作业加载到 Python 侧逐条分类后手动切片。

    口径对照：code/stage 取值走与 26-4 同一 JSON 提取写法（SQLite 编译为
    JSON_EXTRACT，PostgreSQL 编译为 ->>）；文本关键字先 lower() 再 LIKE
    匹配，与 Python 侧小写后子串匹配一致；空错误判 trim 后为空串，trim 的
    字符集与 Python str.strip() 完全一致（见 _SQL_STRIP_CHARS 注释）。"""
    code = Job.result["failure_code"].as_string()
    stage = Job.result["failure_stage"].as_string()
    error = func.coalesce(Job.error, "")
    error_lower = func.lower(error)
    whens = [(code == code_value, code_type)
             for code_value, (code_type, _) in CODE_TYPES.items()]
    whens += [(stage == stage_value, stage_type)
              for stage_value, (stage_type, _) in STAGE_TYPES.items()]
    whens.append((func.trim(error, _SQL_STRIP_CHARS) == "", EMPTY_TYPE[0]))
    for keywords, (text_type, _) in TEXT_TYPES:
        whens.append((or_(*[error_lower.like(f"%{_like_escape(keyword)}%", escape="\\")
                            for keyword in keywords]), text_type))
    return case(*whens, else_=UNKNOWN_TYPE[0])

MAX_ERROR_LINE = 200


def latest_error_line(error):
    """最近日志行：错误文本的首个非空行，截断到 200 字符；无文本返回 None。"""
    if not error:
        return None
    for line in str(error).splitlines():
        line = line.strip()
        if line:
            return line[:MAX_ERROR_LINE]
    return None


def classify_failure(job):
    """按固定口径给一条失败作业分类，返回 (错误类型代码, 中文标签)。"""
    result = job.result or {}
    code = result.get("failure_code")
    if isinstance(code, str) and code in CODE_TYPES:
        return CODE_TYPES[code]
    stage = result.get("failure_stage")
    if isinstance(stage, str) and stage in STAGE_TYPES:
        return STAGE_TYPES[stage]
    error = job.error or ""
    if not error.strip():
        return EMPTY_TYPE
    text = error.lower()
    for keywords, failure_type in TEXT_TYPES:
        if any(keyword in text for keyword in keywords):
            return failure_type
    return UNKNOWN_TYPE


def _iso(value):
    return aware(value).isoformat() if value else None


def failure_detail(db, job):
    """单条失败作业的错误摘要：错误类型、失败时间、同类型首次出现时间、最近日志行。"""
    code, label = classify_failure(job)
    execution = db.scalar(select(Execution).where(Execution.job_id == job.id))
    failed_at = execution.finished_at if execution and execution.finished_at else job.created_at
    # 同类型首次出现：同空间内该错误类型失败作业的最早创建时间；分类直接在 SQL
    # 里按完整口径算（classify_failure_sql），不再先按 failure_code 预筛再
    # 逐行精筛——本条作业自身必属同类，MIN 恒有值，fallback 只是防御。
    # 没有可比对的历史时退化为本条作业自身的失败时间。
    same_type_first = db.scalar(select(func.min(Job.created_at)).where(
        Job.workspace_id == job.workspace_id, Job.status == "failed",
        classify_failure_sql() == code))
    return {"error_type": code, "error_label": label, "failed_at": _iso(failed_at),
            "first_seen_at": _iso(same_type_first or failed_at),
            "latest_error": latest_error_line(job.error)}


def _group_add(groups, code, label, created_at, job_id, job_name, error, count=1, first_at=None):
    """把一条（或一组）失败作业并入分组：计数累加，首次出现取最早时间，最新一
    条取 (created_at, id) 最大者；与旧的全量扫描口径一致（旧口径按时间升序遍历、
    最新一条以后到的为准，即 (created_at, id) 最大者）。"""
    group = groups.setdefault(code, {"error_type": code, "error_label": label, "count": 0,
                                     "first_seen_at": None, "last_seen_at": None,
                                     "latest_job_id": None, "latest_job_name": None,
                                     "latest_error": None, "_first_at": None,
                                     "_latest_at": None, "_latest_id": None})
    group["count"] += count
    first = first_at if first_at is not None else created_at
    if group["_first_at"] is None or first < group["_first_at"]:
        group["_first_at"] = first
        group["first_seen_at"] = _iso(first)
    if group["_latest_at"] is None or (created_at, job_id) >= (group["_latest_at"], group["_latest_id"]):
        group["_latest_at"] = created_at
        group["_latest_id"] = job_id
        group["last_seen_at"] = _iso(created_at)
        group["latest_job_id"] = job_id
        group["latest_job_name"] = job_name
        group["latest_error"] = latest_error_line(error)
    return group


def _grouped_failed_jobs_query(workspace_id, kind=None):
    """无类型失败聚合的取数查询（stage 30-4，45-3 增加 mock 分桶）：按完整
    SQL 分类表达式与 ``result.mock`` 分桶（``PARTITION BY (分类, is_mock)``），
    每组只取最新一行，并附带组内计数与首次出现时间（窗口函数，与 30-1 的
    ``_typed_failed_jobs_query`` 同一模式）。替代 28-3 的两路做法（已知 code
    分桶聚合 + 无码/未知码行 Python 分类合并），code/stage/文本/空错误/未分
    类五路口径都在数据库里一次算清，不再加载全行到 Python 侧分类。kind 给
    定时只取该任务类型。SQLite 与 PostgreSQL 均支持窗口函数与 CASE 分桶。
    ``is_mock`` 列供调用方把演示作业并入单独的 mock 组。"""
    error_type = classify_failure_sql()
    is_mock = mock_condition(True)
    conditions = [Job.workspace_id == workspace_id, Job.status == "failed"]
    if kind:
        conditions.append(Job.kind == kind)
    ranked = select(
        Job.id, Job.name, Job.created_at, Job.error, error_type.label("error_type"),
        is_mock.label("is_mock"),
        func.count().over(partition_by=[error_type, is_mock]).label("type_count"),
        func.min(Job.created_at).over(partition_by=[error_type, is_mock]).label("type_first"),
        func.row_number().over(
            partition_by=[error_type, is_mock],
            order_by=[Job.created_at.desc(), Job.id.desc()]).label("rn"),
    ).where(*conditions).subquery()
    return select(ranked).where(ranked.c.rn == 1)


def _typed_failed_jobs_query(workspace_id, error_type, kind=None, mock=None):
    """按完整 SQL 分类取某一错误类型的失败作业（stage 30-1）：分类直接在数据库
    里按固定口径算（classify_failure_sql() == error_type），每组只取最新一行，
    并附带组内计数与首次出现时间（窗口函数，与 _grouped_failed_jobs_query
    同一模式）。
    kind 给定时只取该任务类型的失败作业。mock 给定时只取演示/非演示作业
    （stage 45-3），不给时不过滤。"""
    conditions = [Job.workspace_id == workspace_id, Job.status == "failed",
                  classify_failure_sql() == error_type]
    if mock is not None:
        conditions.append(mock_condition(mock))
    if kind:
        conditions.append(Job.kind == kind)
    ranked = select(
        Job.id, Job.name, Job.created_at, Job.error,
        func.count().over().label("type_count"),
        func.min(Job.created_at).over().label("type_first"),
        func.row_number().over(
            order_by=[Job.created_at.desc(), Job.id.desc()]).label("rn"),
    ).where(*conditions).subquery()
    return select(ranked).where(ranked.c.rn == 1)


def failure_summary(db, workspace_id, kind=None, error_type=None):
    """失败作业按错误类型分组计数：每组含数量、首次/最近出现时间、最新一条作业与错误行。

    ``error_type`` 给定时只返回该类型一组，``total_failed`` 也只计该类型的
    失败作业数；该类型无失败作业时返回空分组。带 ``error_type`` 时分类直接在
    数据库里按完整口径算（stage 30-1），不再先按 failure_code 预筛再逐行精筛。
    不带 ``error_type`` 时同样改走完整 SQL 分类分桶（stage 30-4）：按分类表达
    式分桶的窗口查询一次取数，每组只取最新一行，附带组内计数与首次出现时间，
    不再分已知 code 分桶与无码/未知码 Python 分类两路合并。

    mock 失败作业单独成组（stage 45-3）：真实分组的计数不含 mock 作业，mock
    作业按同一口径并入一个 ``mock_group``（与 ``groups`` 里的组同一形状，
    ``error_type`` 为 ``"mock"``、标签为“演示数据”），无 mock 失败作业时为
    None；``total_failed`` 计全部失败作业（真实分组计数 + mock 组计数），与
    分组条上展示的组数之和一致；``real_failed`` 只计真实失败作业（真实分组
    计数之和），无 mock 失败作业时等于 ``total_failed``。单条作业
    ``failure_detail`` 不变。
    """
    groups = {}
    mock_groups = {}
    if error_type:
        # 按完整 SQL 分类取该类型失败作业（stage 30-1）：分类直接在数据库里按
        # 固定口径算，不再先按 failure_code 预筛再逐行精筛；窗口函数一次取数
        # 即得组内计数、首次出现时间与最新一条作业，与旧口径一致。
        # mock 拆分：真实组与 mock 组各走一次同口径查询（stage 45-3）。
        for row in db.execute(_typed_failed_jobs_query(workspace_id, error_type, kind, mock=False)).mappings().all():
            _group_add(groups, error_type, ERROR_TYPE_LABELS[error_type], row["created_at"],
                       row["id"], row["name"], row["error"],
                       count=row["type_count"], first_at=row["type_first"])
        for row in db.execute(_typed_failed_jobs_query(workspace_id, error_type, kind, mock=True)).mappings().all():
            _group_add(mock_groups, MOCK_GROUP_TYPE, MOCK_GROUP_LABEL, row["created_at"],
                       row["id"], row["name"], row["error"],
                       count=row["type_count"], first_at=row["type_first"])
    else:
        # 无类型聚合：按完整 SQL 分类分桶一次取数（stage 30-4），每组只取最新
        # 一行，附带组内计数与首次出现时间；五路口径都在数据库里算清。
        # 分桶已按 (分类, is_mock) 拆开（stage 45-3），演示行并入单独的 mock 组。
        for row in db.execute(_grouped_failed_jobs_query(workspace_id, kind)).mappings().all():
            if row["is_mock"]:
                _group_add(mock_groups, MOCK_GROUP_TYPE, MOCK_GROUP_LABEL,
                           row["created_at"], row["id"], row["name"], row["error"],
                           count=row["type_count"], first_at=row["type_first"])
            else:
                _group_add(groups, row["error_type"], ERROR_TYPE_LABELS[row["error_type"]],
                           row["created_at"], row["id"], row["name"], row["error"],
                           count=row["type_count"], first_at=row["type_first"])
    ordered = sorted(groups.values(), key=lambda group: (-group["count"], group["last_seen_at"] or ""))
    for group in ordered:
        del group["_first_at"]
        del group["_latest_at"]
        del group["_latest_id"]
    mock_group = next(iter(mock_groups.values()), None)
    if mock_group is not None:
        del mock_group["_first_at"]
        del mock_group["_latest_at"]
        del mock_group["_latest_id"]
    total = sum(group["count"] for group in ordered) + (mock_group["count"] if mock_group else 0)
    real = sum(group["count"] for group in ordered)
    return {"total_failed": total, "real_failed": real, "groups": ordered, "mock_group": mock_group}
