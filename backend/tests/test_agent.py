import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import create_user, login
from model_platform.errors import Problem
from model_platform.job_models import Job
from model_platform.models import AuditEvent, User
from model_platform.operations_runner import run_assistant
from model_platform.services.assistant_outputs import normalize
from test_assistants import authorize, connection, mock_completion, preview, queue
from test_jobs import node_client, prepare, submit


def test_tools_scope_fields_and_audit(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    job = submit(admin, base, payload)
    route = base + "/agent-tools"
    active = admin.post(route, json={"tool": "active"}).json()["data"]
    assert active["total"] == 1 and active["rows"][0]["queue_reason"]
    with app.state.sessions() as db:
        row = db.get(Job, job["id"])
        row.status = "failed"
        row.result = {"failure_stage": "training", "failure_code": "OUT_OF_MEMORY", "other": "private"}
        row.error = "private"
        db.commit()
    data = admin.post(route, json={"tool": "failed", "limit": 1}).json()["data"]
    assert data["total"] == 1 and data["rows"][0]["result"]["failure_code"] == "OUT_OF_MEMORY"
    assert "private" not in json.dumps(data) and "snapshot" not in data["rows"][0]
    with app.state.sessions() as db:
        assert db.scalar(select(AuditEvent).where(AuditEvent.action == "agent.failed")).target_id == "1/1"
    for body in [{"tool": "stop"}, {"tool": "recent", "limit": 11}, {"tool": "detail"},
                 {"tool": "recent", "user_id": "someone"}]:
        assert admin.post(route, json=body).status_code == 422
    other = admin.post("/api/v1/workspaces", json={"name": "其他空间"}).json()["data"]["id"]
    detail = {"tool": "detail", "job_id": job["id"]}
    assert admin.post(f"/api/v1/workspaces/{other}/agent-tools", json=detail).json()["data"]["total"] == 0
    group_id = admin.get("/api/v1/auth/session").json()["data"]["user"]["group_id"]
    user = create_user(admin, group_id=group_id)
    assert admin.post(base + "/members", json={"user_id": user["id"], "role": "editor"}).is_success
    with TestClient(app) as member:
        login(member, "member")
        assert member.post(route, json=detail).json()["data"]["total"] == 0
        with app.state.sessions() as db:
            db.get(User, user["id"]).deny_actions = ["training.read", "resources.read"]
            db.commit()
        assert member.post(route, json=detail).status_code == 403
        assert member.post(route, json={"tool": "resources"}).status_code == 403
    viewer = create_user(admin, "reader", group_id=group_id)
    assert admin.post(base + "/members", json={"user_id": viewer["id"], "role": "viewer"}).is_success
    with TestClient(app) as client:
        login(client, "reader")
        assert client.post(route, json=detail).status_code == 403


def test_resources_are_limited_to_authorized_devices(app, admin, workspace):
    from model_platform.compute_models import ComputeDevice
    from model_platform.governance_models import DevicePolicy
    base, _ = prepare(app, admin, workspace)
    def query():
        return admin.post(base + "/agent-tools", json={"tool": "resources"}).json()["data"]["rows"]
    with node_client(app, admin, workspace):
        assert query()[0]["idle_gpu"] == 1
        with app.state.sessions() as db:
            gpu = db.scalar(select(ComputeDevice).where(ComputeDevice.kind == "cuda"))
            db.add(DevicePolicy(id=gpu.id, value={"purpose": "inference"}))
            db.commit()
        assert query()[0]["gpu"] == 0 and query()[0]["cpu"] == 1


def test_model_is_opt_in_redacted_and_cannot_apply(app, admin, workspace, monkeypatch):
    base = f"/api/v1/workspaces/{workspace}"
    identifier = connection(admin)
    authorize(admin, base, identifier)
    body = {"purpose": "agent", "question": "我的训练失败了 token=demo-private"}
    url = base + "/assistant-requests"
    assert admin.post(url, json={**body, "connection_id": identifier}).status_code == 403
    authorize(admin, base, identifier, scopes=["agent"])
    output = {"answer": "查询近期失败训练", "tool": "failed"}
    calls = mock_completion(monkeypatch, output)
    item = preview(admin, base, identifier, **body)
    assert not calls and "demo-private" not in json.dumps(item)
    assert set(json.loads(item["preview"]["text"])) == {"question"}
    queue(admin, base, item)
    assert run_assistant(app.state.sessions, app.state.settings) and len(calls) == 1
    path = url + "/" + item["id"]
    assert admin.get(path).json()["data"]["result"] == output
    assert admin.post(path + "/apply", json={"fields": ["batch_size"]}).status_code == 422
    assert admin.get(url + "?purpose=agent").json()["data"][0]["id"] == item["id"]
    second = preview(admin, base, identifier, **body)
    queue(admin, base, second)
    authorize(admin, base, identifier, scopes=["logs"])
    assert run_assistant(app.state.sessions, app.state.settings) and len(calls) == 1
    assert admin.get(url + "/" + second["id"]).json()["data"]["status"] == "failed"


@pytest.mark.parametrize("extra", [{"tool": "submit"}, {"url": "/admin"}, {"script": "run"}, {"job_id": "x"}])
def test_agent_result_is_a_closed_schema(extra):
    with pytest.raises(Problem) as error:
        normalize("agent", json.dumps({"answer": "建议", "tool": "none", **extra}), {})
    assert error.value.code == "INVALID_OUTPUT"


def test_tool_separates_managed_mock_capacity_and_queue_types(app, admin, workspace):
    from model_platform.services.mock_worker import run_mock
    base, payload = prepare(app, admin, workspace)
    node = admin.post("/api/v1/admin/mock-nodes", json={
        "workspace_id": workspace, "name": "托管模拟八卡", "gpu_count": 8,
    })
    assert node.status_code == 201, node.text
    assert not run_mock(app.state.sessions, app.state.settings)
    real = submit(admin, base, {**payload, "device_kind": "cuda", "name": "真实任务"})
    fake = submit(admin, base, {**payload, "device_kind": "cuda", "mock": True,
                                "gpu_count": 8, "name": "模拟任务"})
    url = base + "/agent-tools"
    resources = admin.post(url, json={"tool": "resources"}).json()["data"]["rows"]
    assert [(x["mock"], x["idle_gpu"]) for x in resources] == [(True, 8)]
    jobs = {x["id"]: x for x in admin.post(url, json={"tool": "queued"}).json()["data"]["rows"]}
    assert jobs[real["id"]]["mock"] is False
    assert jobs[real["id"]]["queue_reason"] == "等待可见且规格匹配的设备"
    assert jobs[fake["id"]]["mock"] is True and jobs[fake["id"]]["gpu_count"] == 8
    assert jobs[fake["id"]]["queue_reason"] == "等待模拟调度"
