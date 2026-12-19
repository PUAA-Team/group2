from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import timedelta
from threading import Barrier, BrokenBarrierError

from fastapi.testclient import TestClient
from sqlalchemy import event, select

from conftest import create_group, create_user, login
from model_platform.errors import Problem
from model_platform.models import User
from model_platform.services.budgets import charge_objects
from test_device_purposes import attach, claim, data
from test_jobs import prepare, submit
from model_platform.compute_models import ComputeDevice, ComputeNode
from model_platform.database import new_id, utcnow
from model_platform.job_models import Execution


def test_workspace_budget_full_is_reported_and_blocks_claim(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    with ExitStack() as stack:
        worker, _, _ = attach(app, admin, workspace, stack, "空间总预算节点")
        budget = data(admin.post(f"/api/v1/admin/workspaces/{workspace}/budget", json={
            "revision": 0, "gpu_count": None, "concurrent_jobs": 0, "storage_gib": None,
        }))
        job = submit(admin, base, payload)
        assert job["queue_reason_code"] == "quota_full"
        assert job["queue_reason"] == "等待执行额度"
        assert claim(worker) is None

        budget = data(admin.post(f"/api/v1/admin/workspaces/{workspace}/budget", json={
            "revision": budget["revision"], "gpu_count": None, "concurrent_jobs": 1, "storage_gib": None,
        }))
        assert budget["concurrent_jobs"] == 1
        lease = claim(worker)
        assert lease is not None and lease["job_id"] == job["id"]


def test_workspace_member_subquota_is_reported_and_blocks_claim(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    owner = data(admin.get("/api/v1/auth/session"))["user"]
    member = create_user(admin, account="wsquota", group_id=owner["group_id"])
    data(admin.post(base + "/members", json={
        "user_id": member["id"], "role": "editor", "quota": {"concurrent_jobs": 0},
    }))
    with ExitStack() as stack:
        worker, _, _ = attach(app, admin, workspace, stack, "成员子配额节点")
        member_client = stack.enter_context(TestClient(app))
        login(member_client, "wsquota")
        job = submit(member_client, base, payload)
        assert job["queue_reason_code"] == "quota_full"
        assert job["queue_reason"] == "等待执行额度"
        assert claim(worker) is None

        data(admin.post(base + "/members", json={
            "user_id": member["id"], "role": "editor", "quota": {"concurrent_jobs": 1},
        }))
        lease = claim(worker)
        assert lease is not None and lease["job_id"] == job["id"]


def test_resource_summary_excludes_unapproved_and_revoked_nodes(app, admin, workspace):
    base, _ = prepare(app, admin, workspace)
    with ExitStack() as stack:
        _, approved_node, _ = attach(app, admin, workspace, stack, "正常节点")
        _, pending_node, _ = attach(app, admin, workspace, stack, "待审核节点")
        _, revoked_node, _ = attach(app, admin, workspace, stack, "已撤销节点")
        with app.state.sessions() as db:
            db.get(ComputeNode, pending_node).approved = False
            db.get(ComputeNode, revoked_node).revoked = True
            db.commit()
        result = admin.get(base + "/resources", params={"include_summary": "true"})
        assert result.status_code == 200, result.text
        assert {node["id"] for node in result.json()["data"]} == {approved_node, pending_node, revoked_node}
        assert result.json()["summary"] == {
            "nodes": {"total": 1, "online": 1},
            "cpu": {"total": 1, "occupied": 0, "disconnected_occupied": 0},
            "cuda": {"total": 0, "occupied": 0, "disconnected_occupied": 0},
        }


def test_expired_known_execution_keeps_device_reservation(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    first = submit(admin, base, payload)
    second = submit(admin, base, {**payload, "name": "租约保护后的任务"})
    with ExitStack() as stack:
        worker, node_id, _ = attach(app, admin, workspace, stack, "租约保护节点")
        lease = claim(worker)
        assert lease is not None and lease["job_id"] == first["id"]
        with app.state.sessions() as db:
            db.get(Execution, lease["execution_id"]).lease_until = utcnow() - timedelta(seconds=5)
            db.commit()

        # Worker 仍上报该执行为活跃，不能把它当作失联执行回收并复用同一设备。
        assert claim(worker, known_executions=[lease["execution_id"]]) is None
        current = data(admin.get(base + f"/jobs/{first['id']}"))
        assert current["status"] == "preparing"
        assert current["error"] is None
        with app.state.sessions() as db:
            device = db.scalar(select(ComputeDevice).where(ComputeDevice.node_id == node_id))
            assert device.reserved_execution_id == lease["execution_id"]
        assert data(admin.get(base + f"/jobs/{second['id']}"))["status"] == "queued"

        path = f"/api/worker/v1/executions/{lease['execution_id']}"
        data(worker.post(path + "/finish", json={"status": "failed", "error": "模拟活跃任务结束"}))
        next_lease = claim(worker)
        assert next_lease is not None and next_lease["job_id"] == second["id"]


def test_concurrent_workspace_storage_charges_cannot_exceed_budget(app, admin, workspace):
    groups = [create_group(admin, name=f"存储并发组{i}", quota={
        "gpu_count": 1, "concurrent_jobs": 4, "storage_gib": 50,
    }) for i in range(2)]
    users = [create_user(admin, account=f"store{i}", group_id=groups[i]["id"]) for i in range(2)]
    for user in users:
        data(admin.post(f"/api/v1/workspaces/{workspace}/members", json={
            "user_id": user["id"], "role": "editor",
        }))
    data(admin.post(f"/api/v1/admin/workspaces/{workspace}/budget", json={
        "revision": 0, "gpu_count": None, "concurrent_jobs": None, "storage_gib": 1,
    }))
    barrier = Barrier(2)

    def synchronize_workspace_usage(connection, cursor, statement, parameters, context, many):
        lowered = statement.lower()
        if "sum(stored_objects.size_bytes)" in lowered and "stored_objects.workspace_id" in lowered:
            try:
                barrier.wait(timeout=0.5)
            except BrokenBarrierError:
                pass

    event.listen(app.state.engine, "after_cursor_execute", synchronize_workspace_usage)
    try:
        def charge(index):
            with app.state.sessions() as db:
                actor = db.get(User, users[index]["id"])
                try:
                    charge_objects(db, actor, [{
                        "id": f"dataset:concurrent{index}",
                        "workspace_id": workspace, "kind": "dataset",
                        "object_id": f"obj{index}", "storage_key": f"concurrent/{index}",
                        "size_bytes": 600 * 1024 * 1024,
                    }])
                    db.commit()
                    return "ok"
                except Problem as error:
                    db.rollback()
                    return error.code

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(charge, range(2)))
    finally:
        event.remove(app.state.engine, "after_cursor_execute", synchronize_workspace_usage)
    assert sorted(results) == ["WORKSPACE_STORAGE_LIMIT", "ok"], results


def test_concurrent_workspace_job_budget_admits_only_one_claim(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    groups = [create_group(admin, name=f"调度并发组{i}", quota={
        "gpu_count": 1, "concurrent_jobs": 4, "storage_gib": 50,
    }) for i in range(2)]
    users = [create_user(admin, account=f"claimant{i}", group_id=groups[i]["id"]) for i in range(2)]
    for user in users:
        data(admin.post(base + "/members", json={"user_id": user["id"], "role": "editor"}))
    data(admin.post(f"/api/v1/admin/workspaces/{workspace}/budget", json={
        "revision": 0, "gpu_count": None, "concurrent_jobs": 1, "storage_gib": None,
    }))
    with ExitStack() as stack:
        clients = [stack.enter_context(TestClient(app)) for _ in range(2)]
        for client, user in zip(clients, users):
            login(client, user["account"])
        jobs = [submit(clients[index], base, {**payload, "name": f"并发预算任务{index}"}) for index in range(2)]
        entries = [attach(app, admin, workspace, stack, name) for name in ("并发领取节点甲", "并发领取节点乙")]
        barrier = Barrier(2, timeout=10)

        def take(entry):
            barrier.wait()
            return claim(entry[0])

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(take, entries))
        assert sum(item is not None for item in results) == 1
        winner = next(item for item in results if item is not None)
        assert winner["job_id"] in {job["id"] for job in jobs}
        budget = data(admin.get(f"/api/v1/admin/workspaces/{workspace}/budget"))
        assert budget["usage"]["concurrent_jobs"] == 1


def test_lease_reclaim_keeps_node_lock_against_concurrent_claim(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    cuda_payload = {**payload, "device_kind": "cuda"}
    jobs = [submit(admin, base, {**cuda_payload, "name": f"槽位并发任务{i}"}) for i in range(3)]
    with ExitStack() as stack:
        worker, node_id, _ = attach(app, admin, workspace, stack, "槽位并发节点")
        with app.state.sessions() as db:
            node = db.get(ComputeNode, node_id)
            node.slots = 1
            for index in range(2):
                db.add(ComputeDevice(
                    id=new_id("dev"), node_id=node_id,
                    hardware_id=f"nvidia:slot-test-gpu-{index}", kind="cuda",
                    name=f"测试 GPU {index}", memory_mb=8000, present=True,
                    metrics={"utilization": 0, "used_memory_mb": 0, "driver": "test"},
                ))
            db.commit()
        first = claim(worker)
        assert first is not None and first["job_id"] == jobs[0]["id"]
        with app.state.sessions() as db:
            db.get(Execution, first["execution_id"]).lease_until = utcnow() - timedelta(seconds=5)
            db.commit()

        second_client = stack.enter_context(TestClient(app))
        second_client.headers["Authorization"] = worker.headers["Authorization"]
        start = Barrier(2, timeout=10)
        platform_lock = Barrier(2)

        def synchronize_platform_lock(connection, cursor, statement, parameters, context, many):
            if statement.lstrip().lower().startswith("update platform_settings"):
                try:
                    platform_lock.wait(timeout=0.8)
                except BrokenBarrierError:
                    pass

        def take(client):
            start.wait()
            return claim(client)

        event.listen(app.state.engine, "after_cursor_execute", synchronize_platform_lock)
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(take, (worker, second_client)))
        finally:
            event.remove(app.state.engine, "after_cursor_execute", synchronize_platform_lock)
        assigned = [item for item in results if item is not None]
        assert assigned, results
        assert len({item["execution_id"] for item in assigned}) == 1, results
        with app.state.sessions() as db:
            active = list(db.scalars(select(Execution).where(
                Execution.node_id == node_id, Execution.finished_at.is_(None),
            )))
            assert len(active) == 1
            assert active[0].job_id == assigned[0]["job_id"]
            assert active[0].job_id in {jobs[1]["id"], jobs[2]["id"]}


def test_node_workspace_move_cannot_strand_queued_target(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    target = data(admin.post("/api/v1/workspaces", json={"name": "迁移目标空间"}), 201)["id"]
    with ExitStack() as stack:
        _, node_id, _ = attach(app, admin, workspace, stack, "迁移保护节点")
        job = submit(admin, base, {**payload, "node_id": node_id})
        assert job["status"] == "queued"
        node = data(admin.get(f"/api/v1/resources/nodes/{node_id}"))
        blocked = admin.patch(
            f"/api/v1/resources/nodes/{node_id}",
            headers={"If-Match": f'"{node["revision"]}"'},
            json={"workspace_id": target},
        )
        assert blocked.status_code == 409, blocked.text
        assert data(admin.get(f"/api/v1/resources/nodes/{node_id}"))["workspace_id"] == workspace
        assert data(admin.get(base + f"/jobs/{job['id']}"))["status"] == "queued"

        data(admin.post(base + f"/jobs/{job['id']}/stop"))
        moved = data(admin.patch(
            f"/api/v1/resources/nodes/{node_id}",
            headers={"If-Match": f'"{node["revision"]}"'},
            json={"workspace_id": target},
        ))
        assert moved["workspace_id"] == target
