from contextlib import ExitStack

from fastapi.testclient import TestClient

from conftest import create_user, login
from test_device_purposes import attach, claim, data
from test_jobs import prepare, submit


def test_same_priority_prefers_user_with_fewer_active_jobs(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    owner = data(admin.get("/api/v1/auth/session"))["user"]
    peer = create_user(admin, account="fairpeer", group_id=owner["group_id"])
    data(admin.post(base + "/members", json={"user_id": peer["id"], "role": "editor"}))
    with ExitStack() as stack:
        peer_client = stack.enter_context(TestClient(app))
        login(peer_client, "fairpeer")
        owner_jobs = [submit(admin, base, {**payload, "name": f"公平甲{i}"}) for i in range(2)]
        peer_jobs = [submit(peer_client, base, {**payload, "name": f"公平乙{i}"}) for i in range(2)]
        node_a, _, _ = attach(app, admin, workspace, stack, "公平节点甲")
        node_b, _, _ = attach(app, admin, workspace, stack, "公平节点乙")
        first = claim(node_a)
        second = claim(node_b)
        assert first is not None and first["job_id"] == owner_jobs[0]["id"]
        # 甲的第二个任务创建更早，但甲已有活跃任务；乙没有活跃任务，应在同优先级下优先。
        assert second is not None and second["job_id"] == peer_jobs[0]["id"]
