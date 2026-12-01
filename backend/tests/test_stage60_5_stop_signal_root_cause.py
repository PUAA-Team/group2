"""Stage 60-5：停止指令送达 Worker 的根因核查（59-3 残留）。

核查结论（详见 docs/stage60-5/实施与验收.md）：正常链路下停止信号
不会丢失——`stop_job` 只把作业置为 stopping，Worker 每个 Agent
轮询（约 3 秒）经 `GET /executions/{id}/control` 取回 `stop=true`
后写 cancel.json，训练子进程在下一批/行检查点停下并回传 stopped，
后端 `finish` 按 stopping 映射为已停止。核查发现两处真实缺口，
本文件钉住其中后端一处：

- 租约回收把 stopping 作业误判为失败：Worker 失联、租约过期后
  `reclaim_expired_leases` 原先不分状态一律把作业置为 failed
  （error“执行租约超时，Worker 已失联”），一次用户主动停止在
  失败聚合里多计一条失败；现 stopping 的作业按用户意图以
  stopped 结案且不记错误，执行行状态同步为 stopped，其余状态
  的回收口径不变。
"""
from datetime import timedelta

from sqlalchemy import select

from model_platform.database import utcnow
from model_platform.job_models import Execution, Job
from model_platform.services.scheduler import reclaim_expired_leases
from test_jobs import prepare
from test_stage57_7_stall_alert import _seed_running_job


def _expire_lease(app, job_id):
    with app.state.sessions() as db:
        execution = db.scalar(select(Execution).where(Execution.job_id == job_id))
        assert execution is not None
        execution.lease_until = utcnow() - timedelta(seconds=1)
        db.commit()


def _job_and_execution(app, job_id):
    with app.state.sessions() as db:
        job = db.get(Job, job_id)
        execution = db.scalar(select(Execution).where(Execution.job_id == job_id))
        return (job.status, job.error, execution.status, execution.finished_at is not None)


def test_reclaim_stopping_job_ends_stopped_not_failed(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    stopping_id = _seed_running_job(app, workspace, payload, "停止中失联的训练", status="stopping")
    running_id = _seed_running_job(app, workspace, payload, "运行中失联的训练", status="running")
    _expire_lease(app, stopping_id)
    _expire_lease(app, running_id)
    with app.state.sessions() as db:
        assert reclaim_expired_leases(db) == 2
    assert _job_and_execution(app, stopping_id) == ("stopped", None, "stopped", True)
    assert _job_and_execution(app, running_id) == (
        "failed", "执行租约超时，Worker 已失联", "failed", True)


def test_reclaim_ignores_unexpired_lease(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    job_id = _seed_running_job(app, workspace, payload, "租约未过期的停止中训练",
                               status="stopping")
    with app.state.sessions() as db:
        assert reclaim_expired_leases(db) == 0
    assert _job_and_execution(app, job_id) == ("stopping", None, "assigned", False)
