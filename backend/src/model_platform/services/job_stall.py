"""训练/评估停滞判定（57-7 新立，57-9 扩展，59-3 再扩到 stopping）：
运行中/准备中/正在停止的作业长时间无指标进展即视为停滞。

进展口径：执行记录里 type=metric 的事件（与 57-2 训练曲线同一口径）；
无指标事件时回落到执行开始时间，再无执行记录时回落到作业创建时间——
都不编造。准备中作业通常还没有指标事件，同样走该后备口径判定。
正在停止的作业同样可能卡住：停止指令未送达 Worker 时，执行仍在
原地无进展，超过阈值同样视为停滞，提示文案与处置建议与运行中不同。
阈值默认 30 分钟，可通过环境变量 MT_STALL_AFTER_SECONDS 覆盖（秒）：
非法或非正值时回落默认 1800 秒并记日志；阈值只影响判定，不进前端
展示（详情页横幅仍按分钟数文案）。
60-1：停滞判定三路口径统一走 SQL——GET /jobs 的 stalled 筛选（59-5）、
列表批量 stall_info_map 与单行 stall_info 共用 last_progress_sql() /
stalled_sql()，stalled 标志以 SQL 为准，收口旧 Python 口径在阈值边界
1 秒内的 int() 截断差异；idle 秒数仍在 Python 侧由同一进展时刻算，
只影响“约 X 分钟”文案。
"""
import logging
import os
from datetime import timedelta

from sqlalchemy import func, select

from ..database import aware, utcnow
from ..job_models import Execution, ExecutionEvent, Job

logger = logging.getLogger("model_platform")

STALL_AFTER_SECONDS = 1800


def stall_after_seconds():
    """停滞阈值（秒）：环境变量 MT_STALL_AFTER_SECONDS，默认 1800。

    stall_info 与 stall_info_map 共用该来源；每次判定都重新读环境
    变量，部署方改值后无需重启进程之外的其他操作。空值视同未配；
    非法或非正值时回落默认并记一条警告日志。
    """
    raw = os.environ.get("MT_STALL_AFTER_SECONDS")
    if raw is None or raw.strip() == "":
        return STALL_AFTER_SECONDS
    try:
        value = int(raw)
    except ValueError:
        logger.warning("MT_STALL_AFTER_SECONDS 非法（%r），回落默认 %d 秒",
                       raw, STALL_AFTER_SECONDS)
        return STALL_AFTER_SECONDS
    if value <= 0:
        logger.warning("MT_STALL_AFTER_SECONDS 非正值（%d），回落默认 %d 秒",
                       value, STALL_AFTER_SECONDS)
        return STALL_AFTER_SECONDS
    return value

# 57-9：停滞口径扩到训练 + 评估，状态扩到运行中 + 准备中；服务作业
# （kind=service，状态 ready）与 queued 等状态不在口径内。
# 59-3：状态再扩到 stopping——正在停止的作业卡住同样要提示。
STALLED_KINDS = {"train", "evaluate"}
STALLED_STATUSES = {"running", "preparing", "stopping"}


def _stall_rows(db, jobs, *, now, threshold):
    """一次 SQL 查询取齐口径内作业的进展时刻与停滞标志。

    返回 {job_id: (last_progress, stalled)}，只含 kind/status 口径内的作业；
    stalled 以 stalled_sql() 为准，与 GET /jobs 的 stalled 筛选同一表达式，
    阈值边界上不再与 Python 的 int() 截断口径打架（60-1）。"""
    in_scope = [job for job in jobs
                if job.kind in STALLED_KINDS and job.status in STALLED_STATUSES]
    if not in_scope:
        return {}
    rows = db.execute(select(
        Job.id, last_progress_sql(), stalled_sql(now=now, threshold=threshold)).where(
        Job.id.in_([job.id for job in in_scope]))).all()
    return {job_id: (progress, stalled) for job_id, progress, stalled in rows}


def _assemble_stall(job, progress, stalled, *, moment):
    """由 SQL 取回的进展时刻组装 stall_info 返回体。

    idle 秒数仍在 Python 侧由同一进展时刻算（int() 截断口径不变，只影响
    “约 X 分钟”文案）；stalled 标志以 SQL 为准，不再由 idle 二次判定。
    last_progress_sql() 已把无指标/无执行回落到作业创建时间，progress
    正常不为空，空值仍按创建时间兜底。"""
    if progress is None:
        progress = job.created_at
    idle = int((aware(moment) - aware(progress)).total_seconds())
    idle = max(idle, 0)
    return {"stalled": bool(stalled),
            "last_progress_at": aware(progress).isoformat(),
            "idle_seconds": idle}


def stall_info(db, job, *, now=None, threshold=None):
    """运行中/准备中/正在停止的训练与评估作业的停滞信息；不适用时返回 None（前端只认 stalled）。

    返回：{"stalled": 是否超过阈值, "last_progress_at": 最近进展 ISO 时间,
    "idle_seconds": 无进展秒数}。非训练/评估作业、非运行中/准备中/正在停止作业一律返回 None。
    60-1：stalled 标志改走 stalled_sql()（与 GET /jobs 的 stalled 筛选同一表达式），
    进展时刻取 last_progress_sql()；threshold 未传时走 stall_after_seconds()
    （MT_STALL_AFTER_SECONDS，默认 1800 秒）。
    """
    if job.kind not in STALLED_KINDS or job.status not in STALLED_STATUSES:
        return None
    moment = now or utcnow()
    if threshold is None:
        threshold = stall_after_seconds()
    rows = _stall_rows(db, [job], now=moment, threshold=threshold)
    progress, stalled = rows[job.id]
    return _assemble_stall(job, progress, stalled, moment=moment)


def stall_info_map(db, jobs, *, now=None):
    """列表批量判定：一次 SQL 查询取齐各作业的进展时刻与停滞标志。

    60-1：不再按执行分组查最新 metric 事件再逐行 Python 判定；stalled 标志
    以 stalled_sql() 为准，与 GET /jobs 的 stalled 筛选同一表达式；批量内
    阈值只解析一次，各行共用同一来源。
    """
    jobs = list(jobs)
    moment = now or utcnow()
    threshold = stall_after_seconds()
    rows = _stall_rows(db, jobs, now=moment, threshold=threshold)
    result = {}
    for job in jobs:
        if job.id not in rows:
            result[job.id] = None
            continue
        progress, stalled = rows[job.id]
        result[job.id] = _assemble_stall(job, progress, stalled, moment=moment)
    return result


def last_progress_sql():
    """SQL 表达式：一条作业的最近进展时刻，stall_info / stall_info_map /
    stalled 筛选三路共用（60-1）：最新 metric 事件时间（执行记录里 type=metric
    的事件，取最大 created_at），无指标事件时回落执行开始时间，再无执行记录
    时回落作业创建时间——三者之首个非空值。Execution.job_id 唯一，一作业恰一
    条执行，子查询不产生多行；三列均为 DateTime(timezone=True)，coalesce
    类型一致。"""
    latest_metric = (
        select(func.max(ExecutionEvent.created_at))
        .select_from(ExecutionEvent)
        .join(Execution, Execution.id == ExecutionEvent.execution_id)
        .where(Execution.job_id == Job.id, ExecutionEvent.type == "metric")
        .scalar_subquery()
    )
    execution_started = (
        select(Execution.started_at)
        .where(Execution.job_id == Job.id)
        .scalar_subquery()
    )
    return func.coalesce(latest_metric, execution_started, Job.created_at)


def stalled_sql(*, now=None, threshold=None):
    """停滞判定的 SQL 表达式：进展时刻早于 now - threshold 即停滞，
    kind/status 口径由调用方在 WHERE 里另行限定，供 GET /jobs 的 stalled
    分支直接在 WHERE 里过滤，计数与分页都在数据库里完成；60-1 起，
    列表批量 stall_info_map 与单行 stall_info 的 stalled 标志同样取该
    表达式，三路口径统一。now 未传时取 utcnow()；threshold 未传时走
    stall_after_seconds()（MT_STALL_AFTER_SECONDS，默认 1800 秒，59-4）。

    边界说明：60-1 之前 Python 侧 idle 秒数经 int() 截断，SQL 侧直接比较
    时刻，两者在阈值边界 1 秒内可能有差异；现 stalled 标志一律以 SQL 为准，
    Python 侧的 int() 截断只影响 idle_seconds 的展示值，不再参与判定。
    """
    if threshold is None:
        threshold = stall_after_seconds()
    moment = now or utcnow()
    cutoff = moment - timedelta(seconds=threshold)
    return last_progress_sql() < cutoff
