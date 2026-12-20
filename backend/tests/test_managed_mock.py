from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import create_user, login
from model_platform.compute_models import ComputeDevice
from model_platform.services.mock_worker import run_mock
from test_jobs import prepare, submit


def data(response, status=200):
    assert response.status_code == status, response.text
    return response.json()["data"]


def create(admin, workspace, **changes):
    return admin.post("/api/v1/admin/mock-nodes", json={
        "workspace_id": workspace, "name": "托管演示", "gpu_count": 3, "memory_mb": 8192,
        **changes,
    })


def test_managed_mock_through_resource_and_training_api(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    other = data(admin.post("/api/v1/workspaces", json={"name": "另一个空间"}), 201)["id"]
    node = data(create(admin, workspace), 201)
    assert node["inventory"]["is_mock"] and node["managed_mock"]
    assert not node["online"]
    assert "credential_digest" not in node
    assert create(admin, workspace).status_code == 409
    assert create(admin, other, gpu_count=9).status_code == 422
    assert data(admin.get(f"/api/v1/workspaces/{other}/resources")) == []
    settings, sessions = app.state.settings, app.state.sessions
    assert not run_mock(sessions, settings)  # start the managed heartbeat without any real Worker

    invalid = admin.post(base+"/jobs", json={**payload, "node_id": node["id"], "device_kind": "cuda"})
    assert invalid.status_code == 422 and invalid.json()["error"]["code"] == "NODE_MODE_MISMATCH"
    assert admin.post(base+"/jobs", json={**payload, "device_kind": "cpu", "mock": True}).status_code == 422
    oversized = data(admin.post(base+"/jobs", json={
        **payload, "device_kind": "cuda", "gpu_count": 4, "mock": True, "node_id": node["id"],
    }), 201)
    capacity = admin.post(f"{base}/jobs/{oversized['id']}/submit", headers={"If-Match": str(oversized["revision"])})
    assert capacity.status_code == 409 and capacity.json()["error"]["code"] == "MOCK_CAPACITY_UNAVAILABLE"
    real = submit(admin, base, {**payload, "device_kind": "cpu"})
    job = submit(admin, base, {**payload, "mock": True, "device_kind": "cuda",
                                "gpu_count": 3, "node_id": node["id"]})
    assert admin.post(f"/api/v1/resources/nodes/{node['id']}/revoke").status_code == 409
    assert run_mock(sessions, settings)
    assert not run_mock(sessions, settings)
    finished = data(admin.get(f"{base}/jobs/{job['id']}"))
    assert finished["status"] == "succeeded"
    assert finished["result"] == {"simulated": True, "gpu_count": 3}
    assert not finished.get("output_model_version_id")
    assert not finished.get("artifact_sha256")
    assert data(admin.get(f"{base}/jobs/{real['id']}"))["status"] == "queued"
    logs = data(admin.get(f"{base}/jobs/{job['id']}/events"))
    assert [event["type"] for event in logs] == ["started", "log", "log"]
    assert "3 张模拟 GPU" in logs[1]["payload"]["message"]
    assert "未启动真实训练" in logs[-1]["payload"]["message"]
    listing = admin.get(f"/api/v1/workspaces/{workspace}/resources?include_summary=true").json()
    assert listing["summary"]["cuda"]["total"] == 0
    assert listing["data"][0]["online"]
    with sessions() as db:
        assert all(item.reserved_execution_id is None for item in db.scalars(
            select(ComputeDevice).where(ComputeDevice.node_id == node["id"])))
    assert data(admin.post(f"/api/v1/resources/nodes/{node['id']}/revoke"))["revoked"]
    assert create(admin, workspace).status_code == 201


def test_managed_mock_creation_requires_admin(app, admin, workspace):
    create_user(admin, account="training-member")
    with TestClient(app) as member:
        login(member, account="training-member")
        assert create(member, workspace).status_code == 403
