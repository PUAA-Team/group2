"""训练/评估停滞判定（57-7 新立，57-9 扩展，59-3 再扩到 stopping）：
运行中/准备中/正在停止的作业长时间无指标进展即视为停滞。

进展口径：执行记录里 type=metric 的事件（与 57-2 训练曲线同一口径）；
无指标事件时回落到执行开始时间，再无执行记录时回落到作业创建时间——
都不编造。准备中作业通常还没有指标事件，同样走该后备口径判定。
正在停止的作业同样可能卡住：停止指令未送达 Worker 时，执行仍在
原地无进展，超过阈值同样视为停滞，提示文案与处置建议与运行中不同。
阈值固定 30 分钟（STALL_AFTER_SECONDS），不在配置里放行：
停滞是产品提示口径，不是部署参数。
"""
from sqlalchemy import func, select

from ..database import aware, utcnow
from ..job_models import Execution, ExecutionEvent

STALL_AFTER_SECONDS = 1800

# 57-9：停滞口径扩到训练 + 评估，状态扩到运行中 + 准备中；服务作业
# （kind=service，状态 ready）与 queued 等状态不在口径内。
# 59-3：状态再扩到 stopping——正在停止的作业卡住同样要提示。
STALLED_KINDS = {"train", "evaluate"}
STALLED_STATUSES = {"running", "preparing", "stopping"}

_UNSET = object()


def last_progress_at(db, execution):
    """一条执行的最近进展时间：最新 metric 事件，否则开始时间，否则 None。"""
    if execution is None:
        return None
    latest = db.scalar(select(func.max(ExecutionEvent.created_at)).where(
        ExecutionEvent.execution_id == execution.id, ExecutionEvent.type == "metric"))
    if latest is not None:
        return latest
    return execution.started_at


def stall_info(db, job, execution=None, *, now=None, last_progress=_UNSET):
    """运行中/准备中/正在停止的训练与评估作业的停滞信息；不适用时返回 None（前端只认 stalled）。

    返回：{"stalled": 是否超过阈值, "last_progress_at": 最近进展 ISO 时间,
    "idle_seconds": 无进展秒数}。非训练/评估作业、非运行中/准备中/正在停止作业一律返回 None。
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
    return {"stalled": idle > STALL_AFTER_SECONDS,
            "last_progress_at": aware(last_progress).isoformat(),
            "idle_seconds": idle}


def stall_info_map(db, jobs, executions, *, now=None):
    """列表批量判定：一次查询取齐各执行最新 metric 事件时间。

    executions 为 job_summaries 已取好的 {job_id: Execution}；不适用
    的作业返回 None，与 stall_info 单行口径一致。
    """
    moment = now or utcnow()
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
        result[job.id] = stall_info(db, job, execution, now=moment, last_progress=progress)
    return result
