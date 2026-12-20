"""MW-01 至 MW-08：通过 Worker 协议验证 Mock 八卡调度及故障恢复。"""
from contextlib import ExitStack
from datetime import timedelta

import pytest
from sqlalchemy import select

from model_platform.compute_models import ComputeDevice, ComputeNode
from model_platform.database import utcnow
from model_platform.job_models import Execution, ExecutionEvent, Job
from test_device_purposes import claim, data
from test_jobs import prepare, submit
from test_mock_eight_gpu import attach_mock


@pytest.fixture
def node(app, admin, workspace):
    with ExitStack() as stack:
        yield attach_mock(app, admin, workspace, stack)


@pytest.fixture
def enqueue(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)

    def queue(name):
        return submit(admin, base, {
            **payload, "name": name, "device_kind": "cuda", "gpu_count": 8, "mock": True,
        })["id"]

    return queue


def reservations(app, node_id):
    with app.state.sessions() as db:
        return dict(db.execute(select(ComputeDevice.hardware_id, ComputeDevice.reserved_execution_id)
                               .where(ComputeDevice.node_id == node_id,
                                      ComputeDevice.kind == "cuda")).all())


def execution_path(eid):
    return f"/api/worker/v1/executions/{eid}"


def started(worker, eid):
    return data(worker.post(execution_path(eid) + "/events",
                            json={"seq": 1, "type": "started", "payload": {}}))


@pytest.fixture
def assigned(app, node, enqueue):
    worker, node_id = node
    job_id = enqueue("八卡回归任务")
    lease = claim(worker)
    assert lease and lease["job_id"] == job_id
    eid = lease["execution_id"]
    cards = reservations(app, node_id)
    assert len(cards) == 8 and set(cards) == {d["hardware_id"] for d in lease["devices"]}
    assert all(token and token.startswith(eid) for token in cards.values())
    return job_id, eid, cards


def disconnect(app, node_id):
    with app.state.sessions() as db:
        db.get(ComputeNode, node_id).last_seen_at = utcnow() - timedelta(minutes=5)
        db.commit()


def expire(app, eid):
    with app.state.sessions() as db:
        db.get(Execution, eid).lease_until = utcnow() - timedelta(minutes=1)
        db.commit()


def test_mw01_repeat_claim_keeps_one_assignment(app, node, assigned):
    worker, node_id = node
    job_id, eid, cards = assigned
    again = claim(worker)
    assert again["redelivered"] and again["execution_id"] == eid
    assert claim(worker, known_executions=[eid]) is None
    with app.state.sessions() as db:
        assert db.scalars(select(Execution.id).where(Execution.job_id == job_id)).all() == [eid]
    assert reservations(app, node_id) == cards


def test_mw02_seven_available_cards_never_partially_reserved(app, node, enqueue):
    worker, node_id = node
    job_id = enqueue("等待第八张卡")
    with app.state.sessions() as db:
        device = db.scalar(select(ComputeDevice).where(
            ComputeDevice.node_id == node_id, ComputeDevice.kind == "cuda"))
        device.present = False
        device_id = device.id
        db.commit()
    assert claim(worker) is None
    assert not any(reservations(app, node_id).values())
    with app.state.sessions() as db:
        assert db.get(Job, job_id).status == "queued"
        assert db.scalar(select(Execution.id).where(Execution.job_id == job_id)) is None
        db.get(ComputeDevice, device_id).present = True
        db.commit()
    lease = claim(worker)
    assert lease["job_id"] == job_id and len(lease["devices"]) == 8


def test_mw03_disconnect_preserves_all_reservations(app, admin, node, assigned, enqueue):
    worker, node_id = node
    job_id, eid, cards = assigned
    started(worker, eid)
    waiting = enqueue("等待离线节点")
    disconnect(app, node_id)
    detail = data(admin.get(f"/api/v1/resources/nodes/{node_id}"))
    assert detail["status"] == "离线"
    assert sum(d["status"] == "失联占用" for d in detail["devices"]) == 8
    assert claim(worker, known_executions=[eid]) is None
    assert reservations(app, node_id) == cards
    with app.state.sessions() as db:
        assert db.get(Job, job_id).status == "running"
        assert db.get(Job, waiting).status == "queued"


def test_mw04_expired_lease_releases_all_eight_cards(app, node, assigned, enqueue):
    worker, node_id = node
    job_id, eid, cards = assigned
    expire(app, eid)
    # 仍在 Worker 活跃列表中的执行不能仅因过期就被回收。
    assert claim(worker, known_executions=[eid]) is None
    assert reservations(app, node_id) == cards
    assert claim(worker) is None
    assert reservations(app, node_id) == dict.fromkeys(cards)
    with app.state.sessions() as db:
        job = db.get(Job, job_id)
        assert job.status == "failed" and "超时" in job.error
        assert db.get(Execution, eid).finished_at is not None
    waiting = enqueue("回收后再次分配")
    new = claim(worker)
    assert new["job_id"] == waiting and new["execution_id"] != eid
    assert {d["hardware_id"] for d in new["devices"]} == set(cards)


def test_mw05_reconnect_recovers_execution_and_cursor(app, admin, node, assigned):
    worker, node_id = node
    job_id, eid, cards = assigned
    started(worker, eid)
    disconnect(app, node_id)
    url = f"/api/v1/resources/nodes/{node_id}"
    assert data(admin.get(url))["status"] == "离线"
    data(worker.post("/api/worker/v1/heartbeat", json={
        "protocol_version": 1, "seq": 1, "active_executions": [eid], "metrics": [],
    }))
    assert data(admin.get(url))["status"] != "离线"
    recovered = claim(worker)
    assert recovered["redelivered"] and recovered["execution_id"] == eid
    assert recovered["job_id"] == job_id and recovered["event_seq"] == 1
    assert reservations(app, node_id) == cards
    event = {"seq": 2, "type": "metric", "payload": {"loss": 0.5}}
    assert data(worker.post(execution_path(eid) + "/events", json=event))["next_seq"] == 3


def test_mw06_duplicate_event_does_not_advance_cursor(app, node, assigned):
    worker, _ = node
    _, eid, _ = assigned
    started(worker, eid)
    path = execution_path(eid) + "/events"
    event = {"seq": 2, "type": "metric", "payload": {"loss": 0.25}}
    for _ in range(2):
        assert data(worker.post(path, json=event))["next_seq"] == 3
    conflict = worker.post(path, json={**event, "payload": {"loss": 1}})
    assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "EVENT_CONFLICT"
    with app.state.sessions() as db:
        assert db.get(Execution, eid).event_seq == 2
        events = db.scalars(select(ExecutionEvent).where(
            ExecutionEvent.execution_id == eid).order_by(ExecutionEvent.seq)).all()
        assert [(e.seq, e.payload) for e in events] == [(1, {}), (2, {"loss": 0.25})]


def test_mw07_duplicate_finish_never_bills_mock_gpu(app, admin, workspace, node, assigned):
    worker, node_id = node
    job_id, eid, cards = assigned
    started(worker, eid)
    # 拉开起止时间，避免零时长掩盖误计费。模拟任务不上传真实模型。
    with app.state.sessions() as db:
        db.get(Execution, eid).created_at = utcnow() - timedelta(minutes=2)
        db.commit()
    path = execution_path(eid) + "/finish"
    body = {"status": "failed", "error": "模拟执行结束"}
    receipts = []
    for _ in range(2):
        assert data(worker.post(path, json=body))["status"] == "failed"
        with app.state.sessions() as db:
            execution = db.get(Execution, eid)
            job = db.get(Job, job_id)
            assert execution.finished_at and execution.finish_digest
            assert job.status == "failed" and job.output_model_version_id is None
            receipts.append((execution.finished_at, execution.finish_digest, job.revision))
        usage = data(admin.get(f"/api/v1/workspaces/{workspace}/governance/summary"))["usage"]
        assert usage["gpu_seconds"] == usage["gpu_completed_seconds"] == 0
        assert usage["jobs"]["total"] == 0
    assert receipts[0] == receipts[1]
    assert reservations(app, node_id) == dict.fromkeys(cards)


def test_mw08_late_reports_cannot_affect_reassigned_cards(app, node, assigned, enqueue):
    worker, node_id = node
    old_job, eid, cards = assigned
    started(worker, eid)
    waiting = enqueue("接替旧执行")
    expire(app, eid)
    new = claim(worker)
    assert new["job_id"] == waiting and new["execution_id"] != eid
    started(worker, new["execution_id"])
    current = reservations(app, node_id)
    assert current.keys() == cards.keys()
    assert all(token.startswith(new["execution_id"]) for token in current.values())
    path = execution_path(eid)
    late = worker.post(path + "/events", json={"seq": 2, "type": "metric", "payload": {"loss": 1}})
    assert late.status_code == 409 and late.json()["error"]["code"] == "EVENT_SEQUENCE"
    late = worker.post(path + "/finish", json={"status": "failed", "error": "旧执行迟到"})
    assert late.status_code == 409 and late.json()["error"]["code"] == "FINISH_CONFLICT"
    assert reservations(app, node_id) == current
    with app.state.sessions() as db:
        assert db.get(Job, old_job).status == "failed" and "超时" in db.get(Job, old_job).error
        assert db.get(Execution, eid).event_seq == 1
        assert db.get(Job, waiting).status == "running"
        assert db.get(Execution, new["execution_id"]).finished_at is None
