"""Stage 29-3 失败作业列表 failure_type 分支 SQL 预筛：分类口径下推 SQL，
列表接口直接在 WHERE 里按目标类型过滤，计数与分页都在数据库里完成，不再
把全部候选作业加载到 Python 侧逐条分类后手动切片；SQL 分类与 Python 侧
classify_failure 同口径。"""
from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite

from model_platform.job_models import Job
from model_platform.services.job_failures import KNOWN_ERROR_TYPES, classify_failure, classify_failure_sql
from test_jobs import prepare
from test_stage24_5_job_failures import data, seed_failed

# (name, kind, status, error, result, day)：覆盖 code 优先于文本、未知 code
# 落到文本/阶段/空错误、stage 优先于文本、文本关键字顺序、大小写、空错误
# 三种形态（空串/None/纯空白）、未分类、跨 kind、非失败作业。
SEED = [
    ("码胜文本-显存", "train", "failed", "CUDA out of memory", {"failure_code": "OUT_OF_MEMORY"}, 10),
    ("码胜文本-运行", "train", "failed", "CUDA out of memory", {"failure_code": "RUNTIME_ERROR"}, 11),
    ("纯文本-显存", "train", "failed", "CUDA out of memory", {}, 12),
    ("未知码-显存", "train", "failed", "CUDA out of memory", {"failure_code": "SOME_NEW_CODE"}, 13),
    ("空错误-无码", "train", "failed", "", {}, 14),
    ("空错误-None", "train", "failed", None, {}, 15),
    ("空错误-空白", "train", "failed", "   \n  ", {}, 16),
    ("阶段-产物上传", "train", "failed", "x", {"failure_stage": "artifact_upload"}, 17),
    ("阶段胜文本", "train", "failed", "CUDA out of memory", {"failure_stage": "artifact_upload"}, 18),
    ("未知码落阶段", "train", "failed", "x", {"failure_code": "SOME_NEW_CODE", "failure_stage": "training"}, 19),
    ("未知码空错误", "train", "failed", "", {"failure_code": "SOME_NEW_CODE"}, 20),
    ("码-存储", "train", "failed", "", {"failure_code": "STORAGE_LIMIT"}, 21),
    ("大写关键字", "train", "failed", "CUDA OUT OF MEMORY", {}, 22),
    ("关键字顺序", "train", "failed", "CUDA 超时断开", {}, 23),
    ("未分类", "train", "failed", "某种没见过的报错", {}, 24),
    ("评估-显存", "evaluate", "failed", "CUDA out of memory", {}, 25),
    ("已完成", "train", "succeeded", "CUDA out of memory", {}, 26),
]


def _python_classified(error_type, kind="train"):
    """按 Python 侧 classify_failure 口径算出的期望集合（用 SEED 行重建）。"""
    from types import SimpleNamespace
    names = []
    for name, row_kind, status, error, result, _day in SEED:
        if row_kind != kind or status != "failed":
            continue
        if classify_failure(SimpleNamespace(result=result, error=error))[0] == error_type:
            names.append(name)
    return sorted(names)


def test_failure_type_sql_matches_python_classification(app, admin, workspace):
    """直接对 SQL 分类表达式断言：每种已知类型下 SQL 过滤出的作业集合与
    Python 侧 classify_failure 逐条分类的结果一致。"""
    _, payload = prepare(app, admin, workspace)
    seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], SEED)
    with app.state.sessions() as db:
        for error_type in sorted(KNOWN_ERROR_TYPES):
            rows = db.scalars(select(Job).where(
                Job.workspace_id == workspace, Job.status == "failed",
                classify_failure_sql() == error_type)).all()
            assert sorted(job.name for job in rows) == sorted(
                _python_classified(error_type, kind="train") +
                _python_classified(error_type, kind="evaluate")), error_type


def test_jobs_failure_type_list_uses_sql_pagination(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], SEED)
    base = f"/api/v1/workspaces/{workspace}/jobs"
    # out_of_memory（train）：码胜文本-显存、纯文本-显存、未知码-显存、大写关键字，
    # 按 created_at 倒序分页，total 在数据库里计数。
    page1 = admin.get(base, params={"failure_type": "out_of_memory", "page": 1, "page_size": 2})
    assert [row["name"] for row in data(page1)] == ["大写关键字", "未知码-显存"]
    assert page1.json()["pagination"] == {"page": 1, "page_size": 2, "total": 4}
    page2 = admin.get(base, params={"failure_type": "out_of_memory", "page": 2, "page_size": 2})
    assert [row["name"] for row in data(page2)] == ["纯文本-显存", "码胜文本-显存"]
    assert page2.json()["pagination"]["total"] == 4
    page3 = admin.get(base, params={"failure_type": "out_of_memory", "page": 3, "page_size": 2})
    assert data(page3) == []
    # 最旧在前：顺序反过来。
    oldest = admin.get(base, params={"failure_type": "out_of_memory", "sort": "oldest"})
    assert [row["name"] for row in data(oldest)] == ["码胜文本-显存", "纯文本-显存", "未知码-显存", "大写关键字"]
    # 空错误三种形态都在同一类型里。
    rows = data(admin.get(base, params={"failure_type": "empty_error"}))
    assert [row["name"] for row in rows] == ["未知码空错误", "空错误-空白", "空错误-None", "空错误-无码"]
    # stage 优先于文本、未知码落到阶段、关键字顺序（cuda 在 timeout 之前）。
    rows = data(admin.get(base, params={"failure_type": "artifact_upload"}))
    assert [row["name"] for row in rows] == ["阶段胜文本", "阶段-产物上传"]
    rows = data(admin.get(base, params={"failure_type": "runtime_error"}))
    assert [row["name"] for row in rows] == ["未知码落阶段", "码胜文本-运行"]
    rows = data(admin.get(base, params={"failure_type": "gpu_error"}))
    assert [row["name"] for row in rows] == ["关键字顺序"]
    rows = data(admin.get(base, params={"failure_type": "unclassified"}))
    assert [row["name"] for row in rows] == ["未分类"]


def test_jobs_failure_type_list_combination_filters(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], SEED)
    base = f"/api/v1/workspaces/{workspace}/jobs"
    # kind 组合：只取评估作业。
    rows = data(admin.get(base, params={"failure_type": "out_of_memory", "kind": "evaluate"}))
    assert [row["name"] for row in rows] == ["评估-显存"]
    # 名称搜索组合：只命中大写关键字那条。
    rows = data(admin.get(base, params={"failure_type": "out_of_memory", "q": "大写"}))
    assert [row["name"] for row in rows] == ["大写关键字"]
    # status=failed 与筛选一致；与非失败状态求交集为空页。
    result = admin.get(base, params={"failure_type": "out_of_memory", "status": "failed"})
    assert result.json()["pagination"]["total"] == 4
    result = admin.get(base, params={"failure_type": "out_of_memory", "status": "succeeded"})
    assert data(result) == []
    assert result.json()["pagination"]["total"] == 0
    # 未知类型仍 422。
    assert admin.get(base, params={"failure_type": "no_such_type"}).status_code == 422


def test_classify_failure_sql_compiles_for_sqlite_and_postgresql():
    """分类 CASE 表达式在 SQLite 与 PostgreSQL 方言下均可编译：JSON 取值
    （SQLite 为 JSON_EXTRACT，PostgreSQL 为 ->>），与 26-4/28-3 的核对口径一致。"""
    query = select(Job).where(classify_failure_sql() == "out_of_memory")
    for dialect in (sqlite.dialect(), postgresql.dialect()):
        sql = str(query.compile(dialect=dialect))
        assert "CASE" in sql and "WHEN" in sql
    sqlite_sql = str(query.compile(dialect=sqlite.dialect()))
    assert "JSON_EXTRACT" in sqlite_sql
    pg_sql = str(query.compile(dialect=postgresql.dialect()))
    assert "->>" in pg_sql
