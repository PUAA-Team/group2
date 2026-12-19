from contextlib import ExitStack

from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import create_user, login
from model_platform.job_models import Job
from model_platform.models import AuditEvent
from test_device_purposes import attach, claim, data
from test_jobs import prepare, submit


def test_high_priority_training_preempts_preemptible_and_requeues_from_scratch(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    owner = data(admin.get("/api/v1/auth/session"))["user"]
    peer = create_user(admin, account="preemptpeer", group_id=owner["group_id"])
    data(admin.post(base + "/members", json={"user_id": peer["id"], "role": "editor"}))
    with ExitStack() as stack:
        worker, _, _ = attach(app, admin, workspace, stack, "抢占测试节点")
        peer_client = stack.enter_context(TestClient(app))
        login(peer_client, "preemptpeer")
        victim = submit(admin, base, {
            **payload, "name": "可抢占训练", "priority": 0,
            "config": {**payload.get("config", {}), "preemptible": True},
        })
        victim_lease = claim(worker)
        assert victim_lease is not None and victim_lease["job_id"] == victim["id"]
        preemptor = submit(peer_client, base, {**payload, "name": "高优先级训练", "priority": 5})

        # Worker 上报当前执行仍活跃；节点没有空闲设备时尝试抢占低优先级可抢占任务。
        assert claim(worker, known_executions=[victim_lease["execution_id"]]) is None
        with app.state.sessions() as db:
            old = db.get(Job, victim["id"])
            new = db.get(Job, preemptor["id"])
            assert old.status == "stopping" and old.preempted_by == preemptor["id"]
            assert "抢占" in old.error
            assert new.status == "queued"
            actions = set(db.scalars(select(AuditEvent.action).where(AuditEvent.target_id == victim["id"])))
            assert "jobs.preempt" in actions

        execution_path = f"/api/worker/v1/executions/{victim_lease['execution_id']}"
        control = data(worker.get(execution_path + "/control"))
        assert control["stop"] is True and control["finished"] is False
        finished = data(worker.post(execution_path + "/finish", json={"status": "stopped"}))
        assert finished["status"] == "stopped"

        with app.state.sessions() as db:
            old = db.get(Job, victim["id"])
            requeued_id = (old.result or {}).get("requeued_job_id")
            assert requeued_id
            requeued = db.get(Job, requeued_id)
            assert requeued.status == "queued" and requeued.name.endswith("抢占重排")
            assert requeued.config.get("preemptible") is True
            assert requeued.priority == 0 and requeued.created_by == owner["id"]
            actions = set(db.scalars(select(AuditEvent.action).where(AuditEvent.target_id == requeued.id)))
            assert "jobs.preempt.requeue" in actions

        next_lease = claim(worker)
        assert next_lease is not None and next_lease["job_id"] == preemptor["id"]
