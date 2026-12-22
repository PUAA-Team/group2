import json
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from conftest import create_user, login
from model_platform.assistant_models import AdaptiveAgentRun, AgentAuthorization, AgentWorkflow
from model_platform.database import utcnow
from model_platform.job_models import Job
from model_platform.models import DatasetVersion, User
from model_platform.operations_runner import run_assistant
from model_platform.services.adaptive_agent import LEGACY_MAX_ROUNDS, run_once
from test_agent_workflows import FILE, decide, setup, tick, wait_approval
from test_assistants import authorize, connection
from test_device_purposes import data
from test_jobs import fake_artifact, node_client


def created(admin, base, identifier, *, allow=True, goal="根据现有资产给出可运行的文本分类实验"):
    payload = {"key": uuid4().hex, "goal": goal, "connection_id": identifier, "allow_experiment": allow}
    return base + "/adaptive-agents/" + data(admin.post(base + "/adaptive-agents", json=payload), 201)["id"]


def advance(app, admin, url):
    with app.state.sessions() as db:
        run = db.get(AdaptiveAgentRun, url.split("/")[-1])
        if run.state in {"model", "waiting_experiment", "waiting_tool"}:
            run.next_at = utcnow() - timedelta(seconds=1)
            db.commit()
    run_once(app.state.sessions, app.state.settings)
    return data(admin.get(url))


def pending(app, admin, url, state):
    for _ in range(6):
        current = advance(app, admin, url)
        if current["status"] == state:
            return current
        if current["status"] in {"done", "failed", "cancelled"}:
            break
    raise AssertionError(current)


def confirm_model(admin, url, value):
    assert value["preview"]["details"]["connection"]["endpoint"] == "https://api.example.com/v1"
    return data(admin.post(url + "/model-confirm", json={
        "request_id": value["preview"]["request_id"], "digest": value["preview"]["digest"]}))


def authorize_tool(admin, url, value, mode="once"):
    return data(admin.post(url + "/decision", json={"nonce": value["pending"]["nonce"], "mode": mode}))


def call_model(app, admin, url, state, calls):
    preview = pending(app, admin, url, "model")
    assert preview["model_status"] == "preview"
    n = len(calls)
    assert not run_assistant(app.state.sessions, app.state.settings) and len(calls) == n
    confirm_model(admin, url, preview)
    assert run_assistant(app.state.sessions, app.state.settings) and len(calls) == n + 1
    assert calls[-1] == json.loads(preview["preview"]["details"]["text"])
    return pending(app, admin, url, state)


def force_state(app, url, **changes):
    with app.state.sessions() as db:
        run = db.get(AdaptiveAgentRun, url.split("/")[-1])
        for key, value in changes.items():
            setattr(run, key, value)
        db.commit()


def test_same_model_branches_on_real_observations_and_hands_off_to_workflow(app, admin, workspace, monkeypatch):
    base, _, _ = setup(app, admin, workspace)
    test_dataset = data(admin.post(base + "/dataset-imports",
        data={"name": "本地私有测试集名称", "task_type": "text_classification"},
        files={"file": ("eval.csv", FILE.replace(b"fixture ", b"isolated eval "), "text/csv")}), 201)["version"]
    with app.state.sessions() as db:
        db.get(DatasetVersion, test_dataset["id"]).provenance = {"partition": "test"}
        db.commit()
    provider = connection(admin)
    authorize(admin, base, provider, scopes=["agent"])
    calls = []

    async def model(_settings, _target, messages, **_):
        content = json.loads(messages[1]["content"])
        assert "本地私有测试集名称" not in messages[1]["content"]
        assert test_dataset["id"] not in messages[1]["content"]
        calls.append(content)
        observations = content["observations"]
        available = observations.get("find_data")
        models = observations.get("find_models")
        if "observe_experiment" in observations:
            receipt = observations["observe_experiment"]
            assert receipt["status"] == "succeeded" and receipt["evaluate"] == {"accuracy": 0.75}
            answer = {"tool": "finish", "note": "已获得独立评估结果"}
        elif "propose_experiment" in observations:
            answer = {"tool": "observe_experiment"}
        elif not available:
            answer = {"tool": "find_data", "task_type": "text_classification"}
        elif not available["items"]:
            answer = {"tool": "navigate", "destination": "local_import"}
        elif not models:
            answer = {"tool": "find_models", "task_type": "text_classification"}
        else:
            train = next(item["ref"] for item in available["items"] if item["partition"] == "unassigned")
            test = next(item["ref"] for item in available["items"] if item["partition"] == "test")
            answer = {"tool": "propose_experiment", "dataset": train, "model": models["items"][0]["ref"],
                      "evaluation": test, "device": "cpu", "epochs": 2}
        return json.dumps(answer), {"total_tokens": 40}

    monkeypatch.setattr("model_platform.operations_runner.completion", model)
    full = created(admin, base, provider, goal="做文本分类实验 token=synthetic-only")
    with app.state.sessions() as db:
        run = db.get(AdaptiveAgentRun, full.split("/")[-1])
        run.memory = {**{key: value for key, value in run.memory.items()
                         if key not in {"engine", "allow_direct_experiment"}}, "allow_experiment": True}
        db.commit()
    assert data(admin.get(full))["engine"] == "legacy"
    data_wait = call_model(app, admin, full, "tool_approval", calls)
    assert data_wait["pending"]["tool"] == "find_data" and not data_wait["observations"]
    authorize_tool(admin, full, data_wait, "once")
    with app.state.sessions() as db:
        assert not db.scalar(select(AgentAuthorization).where(AgentAuthorization.operation == "planner_data"))
    data(admin.post(base + "/agent-authorizations", json={"tool": "planner_models", "mode": "once"}))
    # The next model request is prepared only after the data call; it still can't run without a separate approval.
    first_preview = pending(app, admin, full, "model")
    assert len(calls) == 1 and "synthetic-only" not in first_preview["preview"]["details"]["text"]
    assert "find_data" in json.loads(first_preview["preview"]["details"]["text"])["observations"]
    call_model(app, admin, full, "model", calls)
    with app.state.sessions() as db:
        grant = db.scalar(select(AgentAuthorization).where(AgentAuthorization.operation == "planner_models"))
        assert grant.state == "used"
    proposal = call_model(app, admin, full, "tool_approval", calls)
    assert proposal["pending"]["tool"] == "propose_experiment" and not proposal["pending"]["reusable"]
    assert proposal["pending"]["summary"]["测试数据"]["版本 ID"] == test_dataset["id"]
    assert admin.post(full + "/decision", json={"nonce": proposal["pending"]["nonce"], "mode": "always"}).status_code == 422
    with app.state.sessions() as db:
        assert db.scalar(select(func.count()).select_from(AgentWorkflow)) == 0
    authorize_tool(admin, full, proposal)
    next_turn = pending(app, admin, full, "model")
    workflow_id = next_turn["workflow_id"]
    workflow_path = base + "/agent-workflows/" + workflow_id
    data(admin.post(base + "/agent-authorizations", json={"tool": "planner_observe", "mode": "always"}))
    call_model(app, admin, full, "waiting_experiment", calls)
    assert data(admin.get(workflow_path))["status"] == "runnable"
    with app.state.sessions() as db:
        assert db.scalar(select(func.count()).select_from(Job)) == 0
    data(admin.post(base + "/agent-authorizations", json={"tool": "workflow_inspect", "mode": "always"}))

    with node_client(app, admin, workspace) as worker:
        train = wait_approval(app, admin, workflow_path, "train_submit")
        decide(admin, workflow_path, train)
        tick(app, workflow_path, admin)
        assignment = data(worker.post("/api/worker/v1/claim", json={}))
        route = "/api/worker/v1/executions/" + assignment["execution_id"]
        data(worker.post(route + "/events", json={"seq": 1, "type": "started", "payload": {}}))
        data(worker.post(route + "/artifact", files={"file": ("artifact.zip", fake_artifact())}))
        data(worker.post(route + "/finish", json={"status": "succeeded"}))
        evaluation = wait_approval(app, admin, workflow_path, "evaluate_submit")
        decide(admin, workflow_path, evaluation)
        tick(app, workflow_path, admin)
        assignment = data(worker.post("/api/worker/v1/claim", json={}))
        route = "/api/worker/v1/executions/" + assignment["execution_id"]
        data(worker.post(route + "/finish", json={"status": "succeeded", "result": {"accuracy": 0.75, "raw": "never-send"}}))
        tick(app, workflow_path, admin)
        assert tick(app, workflow_path, admin)["status"] == "succeeded"
    finished = call_model(app, admin, full, "done", calls)
    assert finished["pending"]["note"] == "已获得独立评估结果"
    assert "never-send" not in json.dumps(calls)
    assert data(admin.get(full))["workflow_id"] == workflow_id

    empty_space = data(admin.post("/api/v1/workspaces", json={"name": "无数据对照"}), 201)["id"]
    secondary = "/api/v1/workspaces/" + empty_space
    authorize(admin, secondary, provider, scopes=["agent"])
    empty = created(admin, secondary, provider)
    first = call_model(app, admin, empty, "tool_approval", calls)
    authorize_tool(admin, empty, first, "always")
    different = call_model(app, admin, empty, "input", calls)
    assert different["observations"]["find_data"]["items"] == []
    assert different["pending"]["path"] == "/datasets/new" and not different["workflow_id"]
    assert admin.get(full.replace(workspace, empty_space)).status_code == 404


def test_unsafe_schema_acl_stale_model_and_hard_round_cap(app, admin, workspace, monkeypatch):
    base, _, _ = setup(app, admin, workspace)
    provider = connection(admin)
    authorize(admin, base, provider, scopes=["agent"])
    calls = []
    reply = {"tool": "run_command", "command": "fake"}
    async def model(_settings, _target, messages, **_):
        calls.append(json.loads(messages[1]["content"]))
        return json.dumps(reply), {}
    monkeypatch.setattr("model_platform.operations_runner.completion", model)

    invalid = created(admin, base, provider, allow=False)
    failed = call_model(app, admin, invalid, "failed", calls)
    assert failed["pending"]["error"] == "INVALID_OUTPUT"
    assert not any(event["label"] == "收到平台回执" for event in failed["trace"])

    outdated = created(admin, base, provider, allow=False)
    previous = pending(app, admin, outdated, "model")
    req = previous["preview"]
    assert admin.get(base + "/assistant-requests/" + req["request_id"]).status_code == 403
    direct = admin.post(base + "/assistant-requests/" + req["request_id"] + "/confirm",
                        json={"input_digest": req["digest"]})
    assert direct.status_code == 404
    authorize(admin, base, provider, scopes=["agent"])
    stale = admin.post(outdated + "/model-confirm", json={"request_id": req["request_id"], "digest": req["digest"]})
    assert stale.status_code == 409
    assert not run_assistant(app.state.sessions, app.state.settings)
    after_approval = created(admin, base, provider, allow=False)
    confirm_model(admin, after_approval, pending(app, admin, after_approval, "model"))
    authorize(admin, base, provider, scopes=["agent"])
    assert run_assistant(app.state.sessions, app.state.settings) and len(calls) == 1
    assert pending(app, admin, after_approval, "failed")["pending"]["error"] == "PREVIEW_STALE"

    capped = created(admin, base, provider, allow=False)
    with app.state.sessions() as db:
        run = db.get(AdaptiveAgentRun, capped.split("/")[-1])
        run.memory = {key: value for key, value in run.memory.items() if key != "engine"}
        run.round_count = LEGACY_MAX_ROUNDS
        db.commit()
    assert pending(app, admin, capped, "failed")["pending"]["error"] == "AGENT_ROUND_LIMIT"
    assert len(calls) == 1
    stable_target = created(admin, base, provider, allow=False)
    from model_platform.administration_models import ModelConnection
    with app.state.sessions() as db:
        db.get(ModelConnection, provider).revision += 1
        db.commit()
    assert pending(app, admin, stable_target, "failed")["pending"]["error"] == "AGENT_CONNECTION_CHANGED"
    assert len(calls) == 1

    owner = data(admin.get("/api/v1/auth/session"))["user"]
    member = create_user(admin, "plannerdenied", group_id=owner["group_id"])
    data(admin.post(base + "/members", json={"user_id": member["id"], "role": "editor"}))
    with app.state.sessions() as db:
        db.get(User, member["id"]).deny_actions = ["datasets.read"]
        db.commit()
    reply = {"tool": "find_data", "task_type": "text_classification"}
    with TestClient(app) as client:
        login(client, "plannerdenied")
        assert client.get(invalid).status_code == 404
        assert client.post(base + "/agent-authorizations", json={"tool": "planner_data", "mode": "always"}).status_code == 403
        mine = created(client, base, provider, allow=False)
        denied = call_model(app, client, mine, "failed", calls)
        assert denied["pending"]["error"] == "AGENT_TOOL_NOT_OFFERED"
        assert admin.get(mine).status_code == 404


def test_revoking_persistent_grant_before_execution_requires_new_consent(app, admin, workspace, monkeypatch):
    base, _, _ = setup(app, admin, workspace)
    provider = connection(admin)
    authorize(admin, base, provider, scopes=["agent"])
    calls = []
    async def model(_settings, _target, messages, **_):
        calls.append(json.loads(messages[1]["content"]))
        return '{"tool":"find_data","task_type":"text_classification"}', {}
    monkeypatch.setattr("model_platform.operations_runner.completion", model)
    url = created(admin, base, provider, allow=False)
    first = call_model(app, admin, url, "tool_approval", calls)
    authorize_tool(admin, url, first, "always")
    grants = data(admin.get(base + "/agent-authorizations"))["grants"]
    grant = next(row for row in grants if row["tool"] == "planner_data")
    data(admin.post(base + "/agent-authorizations/" + grant["id"] + "/revoke"))
    second = pending(app, admin, url, "tool_approval")
    assert second["pending"]["nonce"] != first["pending"]["nonce"] and second["observations"] == {}
    force_state(app, url, next_at=utcnow() - timedelta(seconds=1))
    expired = pending(app, admin, url, "failed")
    assert expired["pending"]["error"] == "AGENT_STALE_APPROVAL" and len(calls) == 1


def test_session_migration_refuses_downgrade_while_execution_is_live(app, admin, workspace):
    from alembic import command
    from sqlalchemy import inspect
    from model_platform.cli import alembic_config

    base = f"/api/v1/workspaces/{workspace}"
    provider = connection(admin)
    authorize(admin, base, provider, scopes=["agent"])
    url = created(admin, base, provider, allow=False)
    with app.state.sessions() as db:
        row = db.get(AdaptiveAgentRun, url.split("/")[-1])
        row.memory = {key: value for key, value in row.memory.items() if key != "engine"}
        db.commit()
    with pytest.raises(RuntimeError, match="请先结束进行中的智能体执行"):
        with app.state.engine.begin() as db:
            command.downgrade(alembic_config(db), "0024_agent_workflows")
    item = data(admin.get(url))
    data(admin.post(url + "/cancel", json={"revision": item["revision"]}))
    with app.state.engine.begin() as db:
        command.downgrade(alembic_config(db), "0024_agent_workflows")
        tables = inspect(db).get_table_names()
        assert "adaptive_agent_runs" not in tables and "agent_workflows" in tables and "agent_authorizations" in tables
    with app.state.engine.begin() as db:
        command.upgrade(alembic_config(db), "head")
        assert "adaptive_agent_runs" in inspect(db).get_table_names()
