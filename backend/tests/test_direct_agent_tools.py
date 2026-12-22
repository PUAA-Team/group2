"""Exercise model-selected actions through real APIs; the model and worker are substitutes."""
import json

import pytest
from sqlalchemy import func, select

from model_platform.assistant_models import AdaptiveAgentRun, AgentWorkflow
from model_platform.data_models import DataOperation
from model_platform.job_models import Job, JobSubmission
from model_platform.models import DatasetVersion
from model_platform.operations_runner import run_one
from test_adaptive_agent import authorize_tool, call_model, created, pending
from test_agent_workflows import FILE, setup
from test_assistants import authorize, connection
from test_device_purposes import data
from test_jobs import fake_artifact, node_client


def count(app, model):
    with app.state.sessions() as db:
        return db.scalar(select(func.count()).select_from(model))


def finish_worker(worker, *, training):
    assignment = data(worker.post("/api/worker/v1/claim", json={}))
    route = "/api/worker/v1/executions/" + assignment["execution_id"]
    if training:
        data(worker.post(route + "/events", json={"seq": 1, "type": "started", "payload": {}}))
        data(worker.post(route + "/artifact", files={"file": ("artifact.zip", fake_artifact())}))
    data(worker.post(route + "/finish", json={"status": "succeeded", "result": {"accuracy": 0.75, "raw": "never-outbound"}}))


def approve_once(admin, run, value, tool):
    assert value["pending"]["tool"] == tool and not value["pending"]["reusable"]
    nonce = value["pending"]["nonce"]
    assert admin.post(run + "/decision", json={"nonce": nonce, "mode": "always"}).status_code == 422
    authorize_tool(admin, run, value)
    assert admin.post(run + "/decision", json={"nonce": nonce, "mode": "once"}).status_code == 409


@pytest.mark.parametrize("prepared", [True, False], ids=["already-has-independent-test", "model-selects-split"])
def test_model_uses_individual_tools_to_finish_training_and_evaluation(app, admin, workspace, monkeypatch, prepared):
    base, _, plan = setup(app, admin, workspace)
    if prepared:
        holding = data(admin.post(base + "/dataset-imports",
            data={"name": "私有测试集名称", "task_type": "text_classification"},
            files={"file": ("e.csv", FILE.replace(b"fixture ", b"independent test "), "text/csv")}), 201)["version"]
        with app.state.sessions() as db:
            db.get(DatasetVersion, holding["id"]).provenance = {"partition": "test"}
            db.commit()
    provider = connection(admin)
    authorize(admin, base, provider, scopes=["agent"])
    for tool in ("planner_data", "planner_models"):
        data(admin.post(base + "/agent-authorizations", json={"tool": tool, "mode": "always"}))
    calls = []

    async def model(_settings, _target, messages, **_):
        outbound = messages[1]["content"]
        assert all(secret not in outbound for secret in (plan["dataset_version_id"], "私有测试集名称", "never-outbound", "/runs/job_"))
        context = json.loads(outbound)
        calls.append(context)
        assert all(row["tool"] not in {"propose_experiment", "observe_experiment"} for row in context["tools"])
        observation = context["observations"]
        dataset, models = observation.get("find_data"), observation.get("find_models")
        rows = (observation.get("publish_data") or dataset or {}).get("items", [])
        test = next((item["ref"] for item in rows if item["partition"] == "test"), None)
        train = next((item["ref"] for item in rows if item["partition"] in {"train", "unassigned"}), None)
        jobs = observation.get("observe_job", {})
        if "J2" in jobs:
            assert jobs["J2"]["status"] == "succeeded" and jobs["J2"]["metrics"] == {"accuracy": 0.75}
            result = {"tool": "finish", "note": "独立评估已完成"}
        elif ("create_eval" in observation and "submit_job" in observation and observation["submit_job"]["job"] == "J2"):
            result = {"tool": "observe_job", "job": "J2"}
        elif "create_eval" in observation:
            result = {"tool": "submit_job", "job": "J2"}
        elif "J1" in jobs:
            assert jobs["J1"]["status"] == "succeeded" and jobs["J1"]["artifact_ready"]
            result = {"tool": "create_eval", "training": "J1", "dataset": test}
        elif "submit_job" in observation:
            result = {"tool": "observe_job", "job": "J1"}
        elif "create_train" in observation:
            result = {"tool": "submit_job", "job": "J1"}
        elif not dataset:
            result = {"tool": "find_data", "task_type": "text_classification"}
        elif "observe_data" in observation and "publish_data" not in observation:
            assert observation["observe_data"]["status"] == "review"
            result = {"tool": "publish_data", "preparation": "P1"}
        elif "split_data" in observation and "publish_data" not in observation:
            result = {"tool": "observe_data", "preparation": "P1"}
        elif not test:
            result = {"tool": "split_data", "dataset": train}
        elif not models:
            result = {"tool": "find_models", "task_type": "text_classification"}
        else:
            result = {"tool": "create_train", "dataset": train, "model": models["items"][0]["ref"], "device": "cpu", "epochs": 2}
        assert result["tool"] in {row["tool"] for row in context["tools"]}
        return json.dumps(result), {}

    monkeypatch.setattr("model_platform.operations_runner.completion", model)
    before_data = count(app, DatasetVersion)
    run = created(admin, base, provider, goal="请训练一个文本分类模型，做独立评估。")
    assert data(admin.get(run))["engine"] == "direct"
    with app.state.sessions() as db:
        memory = db.get(AdaptiveAgentRun, run.split("/")[-1]).memory
        assert memory["allow_direct_experiment"] and memory["allow_experiment"] is False
    call_model(app, admin, run, "model", calls)  # find_data
    if not prepared:
        split = call_model(app, admin, run, "tool_approval", calls)
        assert count(app, DataOperation) == 0
        approve_once(admin, run, split, "split_data")
        call_model(app, admin, run, "waiting_tool", calls)
        assert run_one(app.state.sessions, app.state.settings)
        publish = call_model(app, admin, run, "tool_approval", calls)
        assert count(app, DatasetVersion) == before_data  # zero published outputs
        approve_once(admin, run, publish, "publish_data")
    call_model(app, admin, run, "model", calls)  # find_models
    train = call_model(app, admin, run, "tool_approval", calls)
    assert count(app, Job) == 0
    approve_once(admin, run, train, "create_train")
    submit_train = call_model(app, admin, run, "tool_approval", calls)
    assert count(app, Job) == 1 and count(app, JobSubmission) == 0
    assert submit_train["pending"]["summary"]["参数"]["epochs"] == 2
    with node_client(app, admin, workspace) as worker:
        approve_once(admin, run, submit_train, "submit_job")
        call_model(app, admin, run, "waiting_tool", calls)
        finish_worker(worker, training=True)
        evaluate = call_model(app, admin, run, "tool_approval", calls)
        assert evaluate["pending"]["summary"]["产物任务"] == submit_train["pending"]["summary"]["草稿 ID"]
        assert evaluate["pending"]["summary"]["数据"]["分区"] == "test"
        approve_once(admin, run, evaluate, "create_eval")
        submit_eval = call_model(app, admin, run, "tool_approval", calls)
        assert count(app, Job) == 2 and count(app, JobSubmission) == 1
        approve_once(admin, run, submit_eval, "submit_job")
        call_model(app, admin, run, "waiting_tool", calls)
        finish_worker(worker, training=False)
    end = call_model(app, admin, run, "done", calls)
    assert end["pending"]["note"] == "独立评估已完成"
    assert end["observations"]["observe_job"]["J2"]["metrics"] == {"accuracy": 0.75}
    assert count(app, JobSubmission) == 2 and count(app, AgentWorkflow) == 0
    assert end["workflow_id"] is None


@pytest.mark.parametrize("change", ["revision", "revoke"])
def test_current_business_rights_and_bound_job_revision_protect_submit(app, admin, workspace, change, monkeypatch):
    base, _, _ = setup(app, admin, workspace)
    provider = connection(admin)
    authorize(admin, base, provider, scopes=["agent"])
    for tool in ("planner_data", "planner_models"):
        data(admin.post(base + "/agent-authorizations", json={"tool": tool, "mode": "always"}))
    calls = []

    async def model(_settings, _target, messages, **_):
        payload = json.loads(messages[1]["content"])
        calls.append(payload)
        observations = payload["observations"]
        if "create_train" in observations:
            choice = {"tool": "submit_job", "job": "J1"}
        elif "find_models" in observations:
            choice = {"tool": "create_train", "dataset": observations["find_data"]["items"][0]["ref"],
                      "model": observations["find_models"]["items"][0]["ref"]}
        elif "find_data" in observations:
            choice = {"tool": "find_models", "task_type": "text_classification"}
        else:
            choice = {"tool": "find_data", "task_type": "text_classification"}
        return json.dumps(choice), {}

    monkeypatch.setattr("model_platform.operations_runner.completion", model)
    run = created(admin, base, provider)
    call_model(app, admin, run, "model", calls)
    call_model(app, admin, run, "model", calls)
    authorize_tool(admin, run, call_model(app, admin, run, "tool_approval", calls))
    approval = call_model(app, admin, run, "tool_approval", calls)
    job_id = approval["pending"]["summary"]["草稿 ID"]
    authorize_tool(admin, run, approval)
    with app.state.sessions() as db:
        job = db.get(Job, job_id)
        if change == "revision":
            job.name = "其他客户端编辑过的草稿"
            job.revision += 1
        else:
            from model_platform.models import User
            owner = db.get(User, job.created_by)
            owner.deny_actions = ["training.write"]
        db.commit()
    result = pending(app, admin, run, "failed")
    if change == "revision":
        assert result["pending"]["error"] == "AGENT_TARGET_CHANGED"
    else:
        assert result["restricted"] and "trace" not in result and "pending" not in result
    with app.state.sessions() as db:
        assert db.get(Job, job_id).status == "draft"
    assert count(app, JobSubmission) == 0 and count(app, AgentWorkflow) == 0


def test_read_only_run_cannot_invoke_an_unoffered_write(app, admin, workspace, monkeypatch):
    base, _, _ = setup(app, admin, workspace)
    provider = connection(admin)
    authorize(admin, base, provider, scopes=["agent"])
    calls = []

    async def model(_settings, _target, messages, **_):
        payload = json.loads(messages[1]["content"])
        calls.append(payload)
        assert "split_data" not in {row["tool"] for row in payload["tools"]}
        return '{"tool":"split_data","dataset":"D1"}', {}

    monkeypatch.setattr("model_platform.operations_runner.completion", model)
    run = created(admin, base, provider, allow=False)
    result = call_model(app, admin, run, "failed", calls)
    assert result["pending"]["error"] == "AGENT_TOOL_NOT_OFFERED"
    assert count(app, DataOperation) == 0


def test_empty_workspace_asks_without_creating_job_or_plan(app, admin, workspace, monkeypatch):
    base = "/api/v1/workspaces/" + workspace
    provider = connection(admin)
    authorize(admin, base, provider, scopes=["agent"])
    data(admin.post(base + "/agent-authorizations", json={"tool": "planner_data", "mode": "always"}))
    calls = []

    async def model(_settings, _target, messages, **_):
        context = json.loads(messages[1]["content"])
        calls.append(context)
        tools = {row["tool"] for row in context["tools"]}
        assert {"create_train", "create_eval", "submit_job"} <= tools
        assert "propose_experiment" not in tools
        if "find_data" in context["observations"]:
            assert context["observations"]["find_data"]["items"] == []
            return json.dumps({"tool": "ask", "question": "请先提供一个可用于文本分类的数据集。"}), {}
        return json.dumps({"tool": "find_data", "task_type": "text_classification"}), {}

    monkeypatch.setattr("model_platform.operations_runner.completion", model)
    run = created(admin, base, provider, goal="请做文本分类并独立评估")
    call_model(app, admin, run, "model", calls)
    result = call_model(app, admin, run, "input", calls)
    assert result["pending"]["question"] == "请先提供一个可用于文本分类的数据集。"
    assert count(app, Job) == 0 and count(app, JobSubmission) == 0 and count(app, AgentWorkflow) == 0
