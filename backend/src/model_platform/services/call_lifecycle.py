import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from datetime import timedelta

from sqlalchemy import func, select, update

from ..database import aware, utcnow
from ..job_models import Execution, ExecutionEvent, Job, ServiceCall


def idle_deadline(db, job, pending):
    """控制指令和界面共用同一截止时间，排队期间不倒计时。"""
    minutes = job.config.get("idle_timeout_minutes")
    if job.status != "ready" or not minutes or pending:
        return None
    last = db.scalar(select(func.max(ServiceCall.completed_at)).where(ServiceCall.job_id == job.id))
    if last is None:
        last = db.scalar(select(func.min(ExecutionEvent.created_at))
                         .join(Execution, Execution.id == ExecutionEvent.execution_id)
                         .where(Execution.job_id == job.id, ExecutionEvent.type == "ready"))
    return aware(last) + timedelta(minutes=minutes) if last is not None else None


def finish_call(call, status, result):
    call.status, call.result, call.completed_at = status, result, utcnow()
    call.elapsed_ms = max(0, round((call.completed_at - aware(call.created_at)).total_seconds() * 1000))


def fail_pending_calls(db, job_id, reason):
    pending = select(ServiceCall).where(ServiceCall.job_id == job_id, ServiceCall.status == "pending")
    for call in db.scalars(pending.order_by(ServiceCall.created_at, ServiceCall.id).with_for_update()):
        finish_call(call, "failed", {"error": reason})


QUEUE_LIMIT = 32
TIMEOUT_RESULT = {"code": "CALL_TIMEOUT", "error": "推理请求已超时，请重试"}


def expire_calls(db, *, job_id=None, call_id=None):
    """仅处理仍在等待的请求。条件更新防止与 Worker 回执、其他控制端争写。"""
    now = utcnow()
    cutoff = now - timedelta(seconds=db.info["settings"].call_timeout_seconds)
    query = select(ServiceCall.id, ServiceCall.created_at).where(
        ServiceCall.status == "pending", ServiceCall.created_at <= cutoff)
    if job_id:
        query = query.where(ServiceCall.job_id == job_id)
    elif call_id:
        query = query.where(ServiceCall.id == call_id)
    else:
        query = query.join(Job).where(Job.kind == "service", Job.status.in_(("ready", "stopping")))
    rows = db.execute(query.order_by(ServiceCall.created_at, ServiceCall.id).limit(256)).all()
    for identifier, created in rows:
        db.execute(update(ServiceCall).where(ServiceCall.id == identifier, ServiceCall.status == "pending")
                   .values(status="failed", result=TIMEOUT_RESULT, completed_at=now,
                           elapsed_ms=round((now - aware(created)).total_seconds() * 1000))
                   .execution_options(synchronize_session=False))
    return bool(rows)


def refresh_timeout(db, call):
    if call.status != "pending" or (utcnow() - aware(call.created_at)).total_seconds() < db.info["settings"].call_timeout_seconds:
        return
    if expire_calls(db, call_id=call.id):
        db.commit()
    db.refresh(call)


def sweep_timeouts(app):
    with app.state.sessions() as db:
        db.info["settings"] = app.state.settings
        if expire_calls(db):
            db.commit()


@asynccontextmanager
async def call_timeout_lifespan(app):
    # 无 Worker 心跳且客户端不再轮询时也要回收；多进程通过条件更新保证幂等。
    async def sweep():
        while True:
            await asyncio.sleep(5)
            try:
                await asyncio.to_thread(sweep_timeouts, app)
            except Exception as exc:
                logging.getLogger("model_platform").warning("call_sweep_failed type=%s", type(exc).__name__)

    task = asyncio.create_task(sweep())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
