from contextlib import ExitStack
import secrets
from uuid import uuid4

from fastapi.testclient import TestClient

from test_compute import enrollment, registration
from test_device_purposes import claim, data
from test_jobs import prepare, submit


def node(app, admin, workspace, stack, name="双卡", mock=False, host_id=None):
    _, code = enrollment(admin, workspace, name=name)
    token = secrets.token_urlsafe(32)
    request = registration(code, token, installation_id=str(uuid4()), machine_id=secrets.token_hex(32))
    request["inventory"]["runtime"].update(trainers=["text-classifier-v1"])
    request["inventory"]["is_mock"] = mock
    request["inventory"]["host_id"] = host_id
    existing = request["inventory"]["devices"][1]
    request["inventory"]["devices"].append({**existing, "uuid": "GPU-other"})
    worker = stack.enter_context(TestClient(app))
    node_id = data(worker.post("/api/worker/v1/register", json=request))["node_id"]
    worker.headers["Authorization"] = "Bearer " + token
    cards = {row["hardware_id"]: row["id"] for row in
        data(admin.get(f"/api/v1/resources/nodes/{node_id}"))["devices"] if row["kind"] == "cuda"}
    return worker, node_id, cards


def test_choice_is_persisted_and_never_falls_back_before_or_after_release(app, admin, workspace):
    base, template = prepare(app, admin, workspace)
    with ExitStack() as stack:
        worker, node_id, cards = node(app, admin, workspace, stack)
        elsewhere, _, _ = node(app, admin, workspace, stack, "另一节点")
        target, other = sorted(cards)
        first = submit(admin, base, {**template, "device_kind": "cuda", "device_id": cards[target]})
        assert first["device_id"] == cards[target] and first["node_id"] == node_id
        second = submit(admin, base, {**template, "device_kind": "cuda", "device_id": cards[target]})
        automatic = submit(admin, base, {**template, "device_kind": "cuda", "node_id": node_id})
        assert claim(elsewhere) is None
        lease = claim(worker)
        assert lease["job_id"] == first["id"] and lease["device"]["hardware_id"] == target
        second_lease = claim(worker, known_executions=[lease["execution_id"]])
        assert second_lease["job_id"] == automatic["id"] and second_lease["device"]["hardware_id"] == other
        assert data(admin.get(base + f"/jobs/{second['id']}"))["status"] == "queued"
        data(worker.post(f"/api/worker/v1/executions/{lease['execution_id']}/finish",
            json={"status": "failed", "error": "正常结束测试回收"}))
        released = claim(worker, known_executions=[second_lease["execution_id"]])
        assert released["job_id"] == second["id"] and released["device"]["hardware_id"] == target


def test_pinned_policy_rechecked_before_submit_and_after_queue(app, admin, workspace):
    base, template = prepare(app, admin, workspace)
    user = data(admin.get("/api/v1/auth/session"))["user"]
    with ExitStack() as stack:
        worker, _, cards = node(app, admin, workspace, stack)
        device = next(iter(cards.values()))
        policy = f"/api/v1/resources/devices/{device}/policy"
        payload = {**template, "device_kind": "cuda", "device_id": device}
        queued = submit(admin, base, payload)
        # Change permissions through the normal admin UI API while jobs are pending.
        blocked = data(admin.post(base + "/jobs", json=payload), 201)
        current = data(admin.post(policy, json={"revision": 0, "deny_users": [user["id"]]}))
        denied = admin.post(base + f"/jobs/{blocked['id']}/submit", headers={"If-Match": str(blocked["revision"])})
        assert denied.status_code == 403
        assert claim(worker) is None
        detail = data(admin.get(base + f"/jobs/{queued['id']}"))
        assert detail["status"] == "queued" and detail["queue_reason_code"] == "pinned_device_unavailable"
        data(admin.post(policy, json={"revision": current["revision"], "deny_users": []}))
        assert claim(worker)["job_id"] == queued["id"]


def test_choice_checks_node_scope_kind_mock_memory_and_exact_victim(app, admin, workspace):
    base, template = prepare(app, admin, workspace)
    ws2 = data(admin.post("/api/v1/workspaces", json={"name": "另一个空间"}), 201)["id"]
    with ExitStack() as stack:
        _, other_node, foreign = node(app, admin, ws2, stack)
        _, _, simulated = node(app, admin, workspace, stack, "模拟节点", mock=True)
        worker, node_id, cards = node(app, admin, workspace, stack)
        first_card, second_card = cards.values()
        payload = {**template, "device_kind": "cuda", "device_id": first_card}
        for overrides, status in (({"mock": True}, 422), ({"device_kind": "cpu"}, 422),
                ({"node_id": other_node}, 404), ({"device_id": next(iter(foreign.values()))}, 404),
                ({"device_id": next(iter(simulated.values()))}, 422), ({"min_memory_mb": 8001}, 422)):
            assert admin.post(base + "/jobs", json={**payload, **overrides}).status_code == status
        low = submit(admin, base, {**payload, "priority": 1, "config": {**template["config"], "preemptible": True}})
        active = claim(worker)
        assert low["id"] == active["job_id"]
        occupy = submit(admin, base, {**template, "device_kind": "cuda", "node_id": node_id, "device_id": second_card})
        non_preemptible = claim(worker, known_executions=[active["execution_id"]])
        assert non_preemptible["job_id"] == occupy["id"]
        high = submit(admin, base, {**payload, "priority": 9, "device_id": second_card})
        assert claim(worker, known_executions=[active["execution_id"], non_preemptible["execution_id"]]) is None
        assert data(admin.get(base + f"/jobs/{low['id']}"))["status"] == "preparing"
        assert data(admin.get(base + f"/jobs/{high['id']}"))["status"] == "queued"

def test_same_physical_card_is_exclusive_across_workers(app, admin, workspace):
    base, template = prepare(app, admin, workspace)
    with ExitStack() as stack:
        worker_a, _, a = node(app, admin, workspace, stack, "Worker A", host_id="same-host")
        worker_b, _, b = node(app, admin, workspace, stack, "Worker B", host_id="same-host")
        shared = next(iter(a))
        first = submit(admin, base, {**template, "device_kind": "cuda", "device_id": a[shared]})
        second = submit(admin, base, {**template, "device_kind": "cuda", "device_id": b[shared]})
        leased = claim(worker_a)
        assert leased["job_id"] == first["id"]
        assert claim(worker_b) is None
        data(worker_a.post(f"/api/worker/v1/executions/{leased['execution_id']}/finish",
            json={"status": "failed", "error": "正常释放测试"}))
        assert claim(worker_b)["job_id"] == second["id"]


def test_migration_with_populated_job_queue_preserves_existing_foreign_keys(app, admin, workspace):
    from alembic import command
    from sqlalchemy import text
    from model_platform.cli import alembic_config

    base, template = prepare(app, admin, workspace)
    old_job = submit(admin, base, template)
    engine = app.state.engine
    with engine.begin() as db:
        command.downgrade(alembic_config(db), "0021_agent_connections")
    paths = {"id": old_job["id"]}
    with engine.begin() as db:
        assert db.scalar(text("SELECT status FROM jobs WHERE id=:id"), paths) == "queued"
        assert db.scalar(text("SELECT job_id FROM job_submissions WHERE job_id=:id"), paths) == old_job["id"]
        command.upgrade(alembic_config(db), "0022_job_device_selection")
    with engine.begin() as db:
        assert db.execute(text("SELECT status,device_id FROM jobs WHERE id=:id"), paths).one() == ("queued", None)
        assert db.execute(text("PRAGMA foreign_key_check")).all() == []
