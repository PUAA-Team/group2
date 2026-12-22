from datetime import timedelta
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from conftest import create_user, login
from model_platform.assistant_models import AgentAuthorization, AgentWorkflow
from model_platform.database import utcnow
from model_platform.errors import Problem
from model_platform.job_models import Job, JobSubmission
from model_platform.models import Dataset, User
from model_platform.operations_runner import run_one
from model_platform.services.agent_workflows import recover_workflows, run_workflow
from model_platform.services.workflow_hf import fetch_public
from model_platform.workflow_schemas import WorkflowHF
from test_device_purposes import data
from test_jobs import fake_artifact, node_client, prepare


FILE = b"text,label\n" + b"".join(f"fixture {label} sample {i},{label}\n".encode()
                                 for label in ("a", "b") for i in range(12))
SHA = "a" * 40


def setup(app, admin, workspace):
    base, spec = prepare(app, admin, workspace)
    result = data(admin.post(base + "/dataset-imports", data={"name": "流程测试语料", "task_type": "text_classification"},
        files={"file": ("train.csv", FILE, "text/csv")}), 201)
    plan = {"name": "工作流验证", "key": uuid4().hex, "model_version_id": spec["model_version_id"],
            "dataset_version_id": result["version"]["id"], "config": {"epochs": 1}}
    path = base + "/agent-workflows"
    return base, path, plan


def tick(app, path, admin, limit=1, expected=None):
    # A fake clock advances the two-second polling interval; no fake business outcome is used here.
    for _ in range(limit):
        with app.state.sessions() as db:
            flow = db.get(AgentWorkflow, path.split("/")[-1])
            if flow.state == "waiting":
                flow.next_at = utcnow() - timedelta(seconds=1)
                db.commit()
        run_workflow(app.state.sessions, app.state.settings)
        result = data(admin.get(path))
        if expected is None or result["step"] == expected or result["status"] in {"failed", "cancelled"}:
            return result
    raise AssertionError(result)


def decide(admin, path, preview, mode="once", status=200):
    return data(admin.post(path + "/decision", json={"nonce": preview["approval"]["nonce"], "mode": mode}), status)


def create_path(admin, path, plan):
    return path + "/" + data(admin.post(path, json=plan), 201)["id"]


def wait_approval(app, admin, path, step):
    for _ in range(8):
        item = tick(app, path, admin)
        if item["status"] in {"failed", "cancelled"} or item["approval"]:
            break
    assert item["status"] == "approval" and item["step"] == step, item
    return item


def test_end_to_end_workflow_with_public_api_and_worker_protocol(app, admin, workspace):
    base, path, plan = setup(app, admin, workspace)
    flow_path = create_path(admin, path, {**plan, "clean": True, "service": True})
    inspection = wait_approval(app, admin, flow_path, "inspect")
    assert data(admin.post(path, json={**plan, "clean": True, "service": True}), 201)["id"] == inspection["id"]
    assert admin.post(path, json={**plan, "name": "不同计划"}).status_code == 409
    decide(admin, flow_path, inspection, "once")
    clean = wait_approval(app, admin, flow_path, "prepare")
    assert clean["approval"]["summary"]["方法"] == "clean"
    decide(admin, flow_path, clean, "always")
    assert tick(app, flow_path, admin)["step"] == "prepared"
    assert run_one(app.state.sessions, app.state.settings)
    publication = wait_approval(app, admin, flow_path, "publish")
    assert not publication["approval"]["can_always"]
    assert admin.post(flow_path + "/decision", json={"nonce": publication["approval"]["nonce"], "mode": "always"}).status_code == 422
    decide(admin, flow_path, publication)
    assert tick(app, flow_path, admin)["step"] == "prepare"
    assert tick(app, flow_path, admin)["step"] == "prepared", "工作空间准备授权应安全重用"
    assert run_one(app.state.sessions, app.state.settings)
    split = wait_approval(app, admin, flow_path, "publish")
    decide(admin, flow_path, split)
    train = wait_approval(app, admin, flow_path, "train_submit")
    train_id = train["context"]["train_job_id"]
    test_id = train["context"]["test_data_id"]
    assert train["context"]["train_data_id"] != test_id
    assert data(admin.get(base + "/jobs/" + train_id))["status"] == "draft"
    decide(admin, flow_path, train)
    assert admin.post(flow_path + "/decision", json={"nonce": train["approval"]["nonce"], "mode": "once"}).status_code == 409
    running = tick(app, flow_path, admin)
    assert running["step"] == "train_wait"
    assert data(admin.get(base + "/jobs/" + train_id))["status"] == "queued"

    with node_client(app, admin, workspace) as worker:
        lease = data(worker.post("/api/worker/v1/claim", json={}))
        assert lease["job_id"] == train_id and lease["kind"] == "train"
        runtime = "/api/worker/v1/executions/" + lease["execution_id"]
        data(worker.post(runtime + "/events", json={"seq": 1, "type": "started", "payload": {}}))
        data(worker.post(runtime + "/artifact", files={"file": ("artifact.zip", fake_artifact())}))
        data(worker.post(runtime + "/finish", json={"status": "succeeded", "result": {"accuracy": 0.8}}))

        # A new operations process leaves existing non-download checkpoints intact.
        recover_workflows(app.state.sessions)
        evaluation = wait_approval(app, admin, flow_path, "evaluate_submit")
        assert evaluation["approval"]["summary"]["数据版本"] == test_id
        assert evaluation["approval"]["summary"]["模型版本 ID"] == evaluation["context"]["model_output_id"]
        decide(admin, flow_path, evaluation)
        assert tick(app, flow_path, admin)["step"] == "evaluate_wait"
        eval_lease = data(worker.post("/api/worker/v1/claim", json={}))
        assert eval_lease["job_id"] == evaluation["context"]["evaluate_job_id"]
        data(worker.post("/api/worker/v1/executions/" + eval_lease["execution_id"] + "/finish",
                         json={"status": "succeeded", "result": {"accuracy": 0.75, "sample_text": "fixture-private"}}))

        service = wait_approval(app, admin, flow_path, "service_submit")
        assert not service["approval"]["can_always"]
        decide(admin, flow_path, service)
        assert tick(app, flow_path, admin)["step"] == "service_wait"
        service_lease = data(worker.post("/api/worker/v1/claim", json={}))
        assert service_lease["job_id"] == service["context"]["service_job_id"]
        data(worker.post("/api/worker/v1/executions/" + service_lease["execution_id"] + "/events",
                         json={"seq": 1, "type": "ready", "payload": {}}))
        complete = tick(app, flow_path, admin, limit=2, expected="report")
        if complete["status"] != "succeeded":
            complete = tick(app, flow_path, admin)
        assert complete["status"] == "succeeded", complete
        assert complete["context"]["report"] == {
            "train": {"accuracy": 0.8}, "evaluate": {"accuracy": 0.75},
            "eval_samples": 6, "service_status": "ready",
        }
        assert "fixture-private" not in str(complete)
    with app.state.sessions() as db:
        assert db.scalar(select(func.count()).select_from(JobSubmission)) == 3
        assert len(db.scalars(select(Job)).all()) == 3


def test_manual_grant_revocation_and_workspace_isolation(app, admin, workspace):
    base, path, plan = setup(app, admin, workspace)
    grant = data(admin.post(base + "/agent-authorizations", json={"tool": "workflow_inspect", "mode": "once"}))
    first = create_path(admin, path, plan)
    assert tick(app, first, admin)["step"] == "prepare"
    second = create_path(admin, path, {**plan, "key": uuid4().hex})
    assert wait_approval(app, admin, second, "inspect")["approval"]["can_always"]
    queued = data(admin.post(base + "/agent-authorizations", json={"tool": "workflow_prepare", "mode": "always"}))
    data(admin.post(base + f"/agent-authorizations/{queued['id']}/revoke"))
    assert wait_approval(app, admin, first, "prepare")["approval"]["can_always"]
    assert admin.post(base + "/agent-tools", json={"tool": "workflow_prepare"}).status_code == 422
    assert admin.post(base + "/agent-authorizations", json={"tool": "train_submit", "mode": "always"}).status_code == 422

    other = data(admin.post("/api/v1/workspaces", json={"name": "另一个空间"}), 201)["id"]
    assert admin.get(first.replace(workspace, other)).status_code == 404
    owner = data(admin.get("/api/v1/auth/session"))["user"]
    member = create_user(admin, "workflowmember", group_id=owner["group_id"])
    data(admin.post(base + "/members", json={"user_id": member["id"], "role": "editor"}))
    with TestClient(app) as client:
        login(client, "workflowmember")
        assert client.get(first).status_code == 404
        assert data(client.get(path)) == []
        mine = create_path(client, path, plan)
        assert admin.get(mine).status_code == 404
        pending = wait_approval(app, client, mine, "inspect")
        decide(client, mine, pending)
        with app.state.sessions() as db:
            db.get(User, member["id"]).deny_actions = ["datasets.read"]
            db.commit()
        hidden = tick(app, mine, client)
        assert hidden["status"] == "failed" and hidden["restricted"] and "context" not in hidden
    with app.state.sessions() as db:
        assert db.get(AgentAuthorization, grant["id"]).state == "used"


def test_cancel_timeout_and_retry_without_reusing_approval(app, admin, workspace):
    _, path, plan = setup(app, admin, workspace)
    first = create_path(admin, path, plan)
    approved = wait_approval(app, admin, first, "inspect")
    with app.state.sessions() as db:
        row = db.get(AgentWorkflow, approved["id"])
        past = utcnow() - timedelta(seconds=1)
        row.next_at = past
        row.approval = {**row.approval, "expires_at": past.isoformat()}
        db.commit()
    assert admin.post(first + "/decision", json={"nonce": approved["approval"]["nonce"], "mode": "once"}).status_code == 409
    expired = tick(app, first, admin)
    assert expired["error"]["code"] == "WORKFLOW_APPROVAL_EXPIRED"
    assert admin.post(first + "/retry", json={"revision": approved["revision"]}).status_code == 409
    data(admin.post(first + "/retry", json={"revision": expired["revision"]}))
    pending = wait_approval(app, admin, first, "inspect")
    assert pending["approval"]["nonce"] != approved["approval"]["nonce"]
    decide(admin, first, pending)
    current = tick(app, first, admin)
    cancelled = data(admin.post(first + "/cancel", json={"revision": current["revision"]}))
    assert cancelled["status"] == "cancelled"
    assert not run_workflow(app.state.sessions, app.state.settings)
    with app.state.sessions() as db:
        assert db.scalar(select(func.count()).select_from(Job)) == 0


def test_hf_requires_exact_once_and_recovery_does_not_replay(app, admin, workspace, monkeypatch):
    base, path, plan = setup(app, admin, workspace)
    hf = {"name": "公开测试数据", "task_type": "text_classification", "repo_id": "org/data",
          "file_path": "train.csv", "revision": SHA}
    plan = {**plan, "dataset_version_id": None, "hf": hf}
    assert admin.post(path, json={**plan, "hf": {**hf, "revision": "main"}}).status_code == 422
    flow_path = create_path(admin, path, plan)
    data(admin.post(base + "/agent-authorizations", json={"tool": "workflow_inspect", "mode": "always"}))
    requests = []

    def fetch(limits, payload, max_bytes):
        requests.append(payload.repo_id)
        with app.state.sessions() as db:
            row = db.get(AgentWorkflow, flow_path.split("/")[-1])
            assert row.state == "fetching", "发出网络请求之前必须先提交认领"
        return FILE, {"commit": payload.revision}

    monkeypatch.setattr("model_platform.services.workflow_hf.fetch_public", fetch)
    pending = wait_approval(app, admin, flow_path, "import")
    assert not requests and not pending["approval"]["can_always"]
    assert pending["approval"]["summary"]["固定提交"] == SHA
    decide(admin, flow_path, pending)
    received = tick(app, flow_path, admin)
    assert received["step"] == "prepare" and requests == ["org/data"]
    assert received["context"]["train_data_id"]
    with app.state.sessions() as db:
        assert db.scalar(select(func.count()).select_from(Dataset).where(Dataset.name == hf["name"])) == 1
        row = db.get(AgentWorkflow, received["id"])
        row.state, row.step = "fetching", "import"
        db.commit()
    recover_workflows(app.state.sessions)
    blocked = data(admin.get(flow_path))
    assert blocked["error"]["code"] == "WORKFLOW_INTERRUPTED"
    assert not run_workflow(app.state.sessions, app.state.settings) and requests == ["org/data"]


def test_hf_transport_allowlist_and_fixed_commit(settings):
    payload = WorkflowHF(name="公开", task_type="text_classification", repo_id="org/data", file_path="train.csv", revision=SHA)
    seen = []
    def handler(request):
        seen.append(request.url.host)
        if len(seen) == 1:
            return httpx.Response(302, headers={"location": "https://cdn-lfs.hf.co/file", "x-repo-commit": SHA})
        return httpx.Response(200, content=b"fixture")
    content, provenance = fetch_public(settings, payload, 100, transport=httpx.MockTransport(handler))
    assert content == b"fixture" and provenance["commit"] == SHA
    assert seen == ["huggingface.co", "cdn-lfs.hf.co"]
    for headers, code in [
        ({"location": "https://fixtures.example.invalid/file", "x-repo-commit": SHA}, "HF_DESTINATION_UNSAFE"),
        ({"location": "https://cdn-lfs.hf.co/file", "x-repo-commit": "b" * 40}, "HF_SOURCE_CHANGED"),
    ]:
        def redirect(request):
            assert request.url.host == "huggingface.co"
            return httpx.Response(302, headers=headers)
        with pytest.raises(Problem) as failure:
            fetch_public(settings, payload, 100, transport=httpx.MockTransport(redirect))
        assert failure.value.code == code


def test_edited_training_draft_cannot_use_old_approval_and_retry_needs_new_decision(app, admin, workspace):
    base, path, plan = setup(app, admin, workspace)
    extra = data(admin.post(base + "/dataset-imports", data={"name": "独立测试", "task_type": "text_classification"},
        files={"file": ("eval.csv", FILE.replace(b"fixture ", b"new fixture "), "text/csv")}), 201)["version"]["id"]
    flow = create_path(admin, path, {**plan, "evaluation_version_id": extra})
    decide(admin, flow, wait_approval(app, admin, flow, "inspect"))
    submitted = wait_approval(app, admin, flow, "train_submit")
    first_id = submitted["context"]["train_job_id"]
    with app.state.sessions() as db:
        job = db.get(Job, first_id)
        job.revision += 1
        job.config = {**job.config, "epochs": 99}
        db.commit()
    decide(admin, flow, submitted)
    blocked = tick(app, flow, admin)
    assert blocked["error"]["code"] == "WORKFLOW_DRAFT_EDITED"
    with app.state.sessions() as db:
        assert db.scalar(select(func.count()).select_from(JobSubmission)) == 0
    data(admin.post(flow + "/retry", json={"revision": blocked["revision"]}))
    pending = wait_approval(app, admin, flow, "train_submit")
    assert pending["context"]["train_job_id"] != first_id
    assert pending["approval"]["nonce"] != submitted["approval"]["nonce"]
    assert pending["approval"]["summary"]["训练参数"]["epochs"] == 1
    decide(admin, flow, pending)
    tick(app, flow, admin)
    with node_client(app, admin, workspace) as worker:
        lease = data(worker.post("/api/worker/v1/claim", json={}))
        data(worker.post("/api/worker/v1/executions/" + lease["execution_id"] + "/finish",
                         json={"status": "failed", "error": "合成失败"}))
    failed = tick(app, flow, admin)
    assert failed["error"]["code"] == "WORKFLOW_JOB_FAILED"
    data(admin.post(flow + "/retry", json={"revision": failed["revision"]}))
    next_pending = wait_approval(app, admin, flow, "train_submit")
    assert len({first_id, pending["context"]["train_job_id"], next_pending["context"]["train_job_id"]}) == 3
    with app.state.sessions() as db:
        assert db.scalar(select(func.count()).select_from(JobSubmission)) == 1


def test_workflow_schema_round_trip_rejects_active_checkpoints(app, admin, workspace):
    from alembic import command
    from sqlalchemy import inspect
    from model_platform.cli import alembic_config

    _, path, plan = setup(app, admin, workspace)
    flow = create_path(admin, path, plan)
    with pytest.raises(RuntimeError, match="请先结束进行中的助手工作流"):
        with app.state.engine.begin() as conn:
            command.downgrade(alembic_config(conn), "0023_agent_authorizations")
    current = data(admin.get(flow))
    data(admin.post(flow + "/cancel", json={"revision": current["revision"]}))
    with app.state.engine.begin() as conn:
        command.downgrade(alembic_config(conn), "0023_agent_authorizations")
        assert "agent_workflows" not in inspect(conn).get_table_names()
        assert "agent_authorizations" in inspect(conn).get_table_names()
    with app.state.engine.begin() as conn:
        command.upgrade(alembic_config(conn), "head")
        assert "agent_workflows" in inspect(conn).get_table_names()
