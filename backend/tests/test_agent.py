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


def grant(client, base, *tools):
    for tool in tools:
        result = client.post(base + "/agent-authorizations", json={"tool": tool, "mode": "always", "limit": 10})
        assert result.status_code == 200, result.text


def test_tools_scope_fields_and_audit(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    job = submit(admin, base, payload)
    route = base + "/agent-tools"
    grant(admin, base, "active", "failed")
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
    assert admin.post(f"/api/v1/workspaces/{other}/agent-tools", json=detail).status_code == 404
    group_id = admin.get("/api/v1/auth/session").json()["data"]["user"]["group_id"]
    user = create_user(admin, group_id=group_id)
    assert admin.post(base + "/members", json={"user_id": user["id"], "role": "editor"}).is_success
    with TestClient(app) as member:
        login(member, "member")
        assert member.post(route, json=detail).status_code == 404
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
    grant(admin, base, "resources")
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
    grant(admin, base, "resources", "queued")
    resources = admin.post(url, json={"tool": "resources"}).json()["data"]["rows"]
    assert [(x["mock"], x["idle_gpu"]) for x in resources] == [(True, 8)]
    jobs = {x["id"]: x for x in admin.post(url, json={"tool": "queued"}).json()["data"]["rows"]}
    assert jobs[real["id"]]["mock"] is False
    assert jobs[real["id"]]["queue_reason"] == "等待可见且规格匹配的设备"
    assert jobs[fake["id"]]["mock"] is True and jobs[fake["id"]]["gpu_count"] == 8
    assert jobs[fake["id"]]["queue_reason"] == "等待模拟调度"


def test_experiment_tools_only_list_current_workspace_and_allowlisted_metadata(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    other = admin.post("/api/v1/workspaces", json={"name": "独立空间"}).json()["data"]["id"]
    assert admin.post(f"/api/v1/workspaces/{other}/presets", json={"task_types": ["text_classification"]}).status_code == 200
    route = base + "/agent-tools"
    versions = {}
    grant(admin, base, "datasets", "models")
    grant(admin, f"/api/v1/workspaces/{other}", "datasets", "models")
    for tool in ("datasets", "models"):
        current = admin.post(route, json={"tool": tool}).json()["data"]
        foreign = admin.post(f"/api/v1/workspaces/{other}/agent-tools", json={"tool": tool}).json()["data"]
        assert current["total"] == foreign["total"] == 1
        row = current["rows"][0]
        versions[tool] = row["version_id"]
        assert current["rows"][0]["id"] != foreign["rows"][0]["id"]
        assert row["training_ready"]
        assert not {"source_ref", "storage_key", "sha256", "description"} & row.keys()
    assert versions == {"datasets": payload["dataset_version_id"], "models": payload["model_version_id"]}

    with app.state.sessions() as db:
        from model_platform.models import DatasetVersion
        db.get(DatasetVersion, versions["datasets"]).provenance = {"partition": "test"}
        db.commit()
    assert not admin.post(route, json={"tool": "datasets"}).json()["data"]["rows"][0]["training_ready"]

    group_id = admin.get("/api/v1/auth/session").json()["data"]["user"]["group_id"]
    user = create_user(admin, "assetreader", group_id=group_id)
    assert admin.post(base + "/members", json={"user_id": user["id"], "role": "editor"}).is_success
    with TestClient(app) as member:
        login(member, "assetreader")
        assert member.post(route, json={"tool": "datasets"}).status_code == 200
        with app.state.sessions() as db:
            db.get(User, user["id"]).deny_actions = ["datasets.read", "models.read", "services.read"]
            db.commit()
        for tool in ("datasets", "models", "services"):
            assert member.post(route, json={"tool": tool}).status_code == 403


def test_experiment_job_queries_only_report_own_jobs_with_safe_metrics(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    own = submit(admin, base, payload)
    second = submit(admin, base, {**payload, "name": "另一项"})
    with app.state.sessions() as db:
        evaluation = db.get(Job, own["id"])
        evaluation.kind = "evaluate"
        evaluation.status = "succeeded"
        evaluation.result = {"accuracy": 0.75, "loss": 0.4, "private_samples": ["not-returned"]}
        service = db.get(Job, second["id"])
        service.kind = "service"
        service.status = "ready"
        db.commit()
    route = base + "/agent-tools"
    grant(admin, base, "evaluations", "services")
    evaluations = admin.post(route, json={"tool": "evaluations"}).json()["data"]
    assert evaluations["total"] == 1
    assert evaluations["rows"][0]["metrics"] == {"accuracy": 0.75, "loss": 0.4}
    assert "not-returned" not in json.dumps(evaluations)
    assert admin.post(route, json={"tool": "services"}).json()["data"]["rows"][0]["status"] == "ready"
    group_id = admin.get("/api/v1/auth/session").json()["data"]["user"]["group_id"]
    user = create_user(admin, "ownreader", group_id=group_id)
    assert admin.post(base + "/members", json={"user_id": user["id"], "role": "editor"}).is_success
    with TestClient(app) as member:
        login(member, "ownreader")
        grant(member, base, "evaluations", "services")
        for tool in ("evaluations", "services"):
            assert member.post(route, json={"tool": tool}).json()["data"]["total"] == 0
    assert normalize("agent", json.dumps({"answer": "只读查看评估", "tool": "evaluations"}), {})["tool"] == "evaluations"
