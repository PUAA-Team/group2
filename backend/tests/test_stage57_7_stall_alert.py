"""Stage 57-7：训练停滞提醒——长时间无进展的运行中作业给提示横幅。

后端在 job_view / job_summaries 里补 stall 字段（运行中训练作业才有）：
进展口径为最新 metric 事件（与 57-2 训练曲线同一口径），无指标事件时
回落执行开始时间，再无执行记录时回落作业创建时间；超过 30 分钟无进展
即 stalled。前端在作业列表行、详情页与工作台最近训练行渲染提示。
"""
from datetime import timedelta

from sqlalchemy import select

from model_platform.database import new_id, utcnow
from model_platform.job_models import Execution, ExecutionEvent, Job
from model_platform.models import User
from test_jobs import prepare
from test_stage46_1_failed_mock_job_badge import data, seed_node


def _seed_running_job(app, workspace, payload, name, *, kind="train", status="running",
                      metric_minutes_ago=None, started_minutes_ago=60, created_minutes_ago=60,
                      with_execution=True):
    """直建运行中作业；metric_minutes_ago 为最近一次指标事件距今分钟数
    （None 表示无指标事件），started/created 分别回落到开始/创建时间。"""
    with app.state.sessions() as db:
        actor = db.scalar(select(User).where(User.account == "owner"))
        job = Job(id=new_id("job"), workspace_id=workspace, created_by=actor.id, name=name,
                  kind=kind, status=status, config={"epochs": 10},
                  model_version_id=payload["model_version_id"],
                  dataset_version_id=payload["dataset_version_id"],
                  created_at=utcnow() - timedelta(minutes=created_minutes_ago))
        db.add(job)
        db.commit()
        if with_execution:
            node_id, device_id = seed_node(app, workspace, f"节点-{name}", ["NVIDIA GeForce RTX 4090"])
            execution = Execution(id=new_id("exe"), job_id=job.id, node_id=node_id, device_id=device_id,
                                  lease_until=utcnow() + timedelta(seconds=600),
                                  started_at=utcnow() - timedelta(minutes=started_minutes_ago))
            db.add(execution)
            db.commit()
            if metric_minutes_ago is not None:
                db.add(ExecutionEvent(id=f"{execution.id}:1", execution_id=execution.id, seq=1,
                                      type="metric", payload={"epoch": 3, "loss": 0.5},
                                      created_at=utcnow() - timedelta(minutes=metric_minutes_ago)))
                db.commit()
        return job.id


def _stall(app, admin, workspace, job_id):
    return data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/{job_id}"))["stall"]


def test_running_train_job_stalled_after_30_minutes_without_metric(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    job_id = _seed_running_job(app, workspace, payload, "停滞的训练", metric_minutes_ago=40)
    stall = _stall(app, admin, workspace, job_id)
    assert stall["stalled"] is True
    assert 2340 <= stall["idle_seconds"] <= 2460
    assert stall["last_progress_at"] is not None


def test_running_train_job_not_stalled_with_recent_metric(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    job_id = _seed_running_job(app, workspace, payload, "正常的训练", metric_minutes_ago=5)
    stall = _stall(app, admin, workspace, job_id)
    assert stall["stalled"] is False
    assert 240 <= stall["idle_seconds"] <= 360


def test_running_train_job_without_metric_falls_back_to_started_at(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    job_id = _seed_running_job(app, workspace, payload, "无指标的训练",
                               metric_minutes_ago=None, started_minutes_ago=40)
    stall = _stall(app, admin, workspace, job_id)
    assert stall["stalled"] is True
    assert 2340 <= stall["idle_seconds"] <= 2460


def test_running_train_job_without_execution_falls_back_to_created_at(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    job_id = _seed_running_job(app, workspace, payload, "无执行的训练",
                               with_execution=False, created_minutes_ago=40)
    stall = _stall(app, admin, workspace, job_id)
    assert stall["stalled"] is True
    assert 2340 <= stall["idle_seconds"] <= 2460


def test_finished_and_non_train_jobs_have_no_stall(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    finished = _seed_running_job(app, workspace, payload, "已完成的训练",
                                 status="succeeded", metric_minutes_ago=90)
    assert _stall(app, admin, workspace, finished) is None
    # 57-9：评估作业已纳入停滞口径，运行中评估 90 分钟无进展同样给 stall；
    # 服务作业仍不在口径内。
    evaluating = _seed_running_job(app, workspace, payload, "运行中的评估",
                                   kind="evaluate", metric_minutes_ago=90)
    stall = _stall(app, admin, workspace, evaluating)
    assert stall["stalled"] is True
    serving = _seed_running_job(app, workspace, payload, "运行中的服务",
                                kind="service", metric_minutes_ago=90)
    assert _stall(app, admin, workspace, serving) is None


def test_job_list_returns_stall_for_each_row(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    stalled = _seed_running_job(app, workspace, payload, "列表里停滞的", metric_minutes_ago=45)
    fresh = _seed_running_job(app, workspace, payload, "列表里正常的", metric_minutes_ago=5)
    rows = {row["id"]: row for row in data(admin.get(base + "/jobs", params={"kind": "train"}))}
    assert rows[stalled]["stall"]["stalled"] is True
    assert rows[fresh]["stall"]["stalled"] is False
    assert 2640 <= rows[stalled]["stall"]["idle_seconds"] <= 2760
