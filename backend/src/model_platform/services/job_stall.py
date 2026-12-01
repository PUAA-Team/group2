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

_UNSET = object()


def last_progress_sql():
    """SQL 表达式：一条作业的最近进展时刻，与 stall_info 的 Python 口径一致：
    最新 metric 事件时间（执行记录里 type=metric 的事件，取最大 created_at），
    无指标事件时回落执行开始时间，再无执行记录时回落作业创建时间——三者之
    首个非空值。Execution.job_id 唯一，一作业恰一条执行，子查询不产生多行；
    三列均为 DateTime(timezone=True)，coalesce 类型一致。"""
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
    """停滞判定的 SQL 等价表达式：进展时刻早于 now - threshold 即停滞，
    与 stall_info 的 Python 口径一致（kind/status 口径由调用方在 WHERE 里
    另行限定，供 GET /jobs 的 stalled 分支直接在 WHERE 里过滤，计数与分页
    都在数据库里完成）。now 未传时取 utcnow()；threshold 未传时走
    stall_after_seconds()（MT_STALL_AFTER_SECONDS，默认 1800 秒，59-4）。

    边界说明：Python 侧 idle 秒数经 int() 截断，SQL 侧直接比较时刻，两者
    在阈值边界 1 秒内可能有差异，判定测试避开边界（与 29-3 分类下推同一取舍）。
    """
    if threshold is None:
        threshold = stall_after_seconds()
    moment = now or utcnow()
    cutoff = moment - timedelta(seconds=threshold)
    return last_progress_sql() < cutoff


def last_progress_at(db, execution):
    """一条执行的最近进展时间：最新 metric 事件，否则开始时间，否则 None。"""
    if execution is None:
        return None
    latest = db.scalar(select(func.max(ExecutionEvent.created_at)).where(
        ExecutionEvent.execution_id == execution.id, ExecutionEvent.type == "metric"))
    if latest is not None:
        return latest
    return execution.started_at


def stall_info(db, job, execution=None, *, now=None, last_progress=_UNSET, threshold=None):
    """运行中/准备中/正在停止的训练与评估作业的停滞信息；不适用时返回 None（前端只认 stalled）。

    返回：{"stalled": 是否超过阈值, "last_progress_at": 最近进展 ISO 时间,
    "idle_seconds": 无进展秒数}。非训练/评估作业、非运行中/准备中/正在停止作业一律返回 None。
    threshold 未传时走 stall_after_seconds()（MT_STALL_AFTER_SECONDS，默认 1800 秒）。
    """
    if job.kind not in STALLED_KINDS or job.status not in STALLED_STATUSES:
        return None
    if execution is None:
        execution = db.scalar(select(Execution).where(Execution.job_id == job.id))
    if last_progress is _UNSET:
        last_progress = last_progress_at(db, execution)
    if last_progress is None:
        last_progress = job.created_at
    moment = now or utcnow()
    idle = int((aware(moment) - aware(last_progress)).total_seconds())
    idle = max(idle, 0)
    if threshold is None:
        threshold = stall_after_seconds()
    return {"stalled": idle > threshold,
            "last_progress_at": aware(last_progress).isoformat(),
            "idle_seconds": idle}


def stall_info_map(db, jobs, executions, *, now=None):
    """列表批量判定：一次查询取齐各执行最新 metric 事件时间。

    executions 为 job_summaries 已取好的 {job_id: Execution}；不适用
    的作业返回 None，与 stall_info 单行口径一致。
    """
    moment = now or utcnow()
    # 59-4：阈值只解析一次，批量内各行共用同一来源（stall_after_seconds），
    # 避免同一批作业里环境变量中途变化造成口径不一致。
    threshold = stall_after_seconds()
    stalled = [job for job in jobs if job.kind in STALLED_KINDS and job.status in STALLED_STATUSES]
    if not stalled:
        return {job.id: None for job in jobs}
    execution_ids = [executions[job.id].id for job in stalled if executions.get(job.id)]
    latest = {}
    if execution_ids:
        for execution_id, created in db.execute(select(
                ExecutionEvent.execution_id, func.max(ExecutionEvent.created_at)).where(
                ExecutionEvent.execution_id.in_(execution_ids),
                ExecutionEvent.type == "metric").group_by(ExecutionEvent.execution_id)):
            latest[execution_id] = created
    result = {}
    for job in jobs:
        if job.kind not in STALLED_KINDS or job.status not in STALLED_STATUSES:
            result[job.id] = None
            continue
        execution = executions.get(job.id)
        progress = latest.get(execution.id) if execution else None
        if progress is None and execution is not None:
            progress = execution.started_at
        result[job.id] = stall_info(db, job, execution, now=moment, last_progress=progress,
                                    threshold=threshold)
    return result
