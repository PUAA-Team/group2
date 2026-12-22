"""Conversation delivery, autonomous completion and idle follow-up with a fake provider."""

import json
from uuid import uuid4

from sqlalchemy import func, select
import pytest

from model_platform.administration_models import ModelConnection
from model_platform.assistant_models import AdaptiveAgentRun, AssistantRequest
from model_platform.data_models import DataOperation
from model_platform.database import utcnow
from model_platform.errors import Problem
from model_platform.models import DatasetVersion
from model_platform.operations_runner import run_assistant, run_one
from test_adaptive_agent import advance, authorize_tool, force_state, pending
from test_agent_workflows import setup
from test_assistants import authorize, connection
from test_device_purposes import data

DELIVERY = {"endpoint": "https://api.example.com/v1", "model": "test"}


def new_chat(admin, base, conn, **kwargs):
    payload = {"key": uuid4().hex, "goal": "先查看数据状态", "connection_id": conn, "delivery": DELIVERY, **kwargs}
    return base + "/adaptive-agents/" + data(admin.post(base + "/adaptive-agents", json=payload), 201)["id"]


def send_message(admin, url, text, key=None, **extra):
    return admin.post(url + "/messages", json={"key": key or uuid4().hex, "message": text, "delivery": DELIVERY, **extra})


def mocked_model(monkeypatch, choose):
    calls = []

    async def completion(_settings, target, messages, **_):
        assert target.endpoint == DELIVERY["endpoint"]
        context = json.loads(messages[1]["content"])
        assert "remaining_rounds" not in context
        calls.append(context)
        return json.dumps(choose(len(calls), context)), {"total_tokens": 15}

    monkeypatch.setattr("model_platform.operations_runner.completion", completion)
    return calls


def deliver(app, admin, url):
    turn = pending(app, admin, url, "model")
    assert turn["model_status"] == "queued" and "preview" not in turn
    assert run_assistant(app.state.sessions, app.state.settings)
    return advance(app, admin, url)


def test_continue_without_step_limit_and_pause_repeated_reads(app, admin, workspace, monkeypatch):
    base, _, _ = setup(app, admin, workspace)
    conn = connection(admin)
    authorize(admin, base, conn, scopes=["agent"], daily_requests=100)
    data(admin.post(base + "/agent-authorizations", json={"tool": "planner_data", "mode": "always"}))
    calls = mocked_model(monkeypatch, lambda n, context:
        {"tool": "finish", "note": "核对完成"} if n == 23 else
        {"tool": "find_data", "task_type": "text_classification", "progress": "正在核对数据状态"})
    url = new_chat(admin, base, conn)
    for index in range(22):
        deliver(app, admin, url)
        with app.state.sessions() as db:
            version = db.scalar(select(DatasetVersion))
            version.sample_count += 1
            db.commit()
        assert advance(app, admin, url)["status"] == "planning"
    deliver(app, admin, url)
    done = pending(app, admin, url, "done")
    assert len(calls) == 23 and "round_limit" not in done
    assert done["messages"][-1]["text"] == "核对完成"
    assert len(done["history"]["items"]) == 40 and done["history"]["before"]
    sequences = {item["sequence"] for item in done["history"]["items"]}
    cursor = done["history"]["before"]
    while cursor:
        page = data(admin.get(url + f"/history?before={cursor}"))
        assert not sequences.intersection(item["sequence"] for item in page["items"])
        sequences.update(item["sequence"] for item in page["items"])
        cursor = page["before"]
    assert min(sequences) == 1 and len(sequences) > 64
    wrong = data(admin.post("/api/v1/workspaces", json={"name": "无共享空间"}), 201)["id"]
    assert admin.get(url.replace(workspace, wrong) + "/history").status_code == 404
    assert any(row["text"] == "正在核对数据状态" for row in done["messages"])

    # An unchanged result from one identical read is not a new plan. The circuit
    # breaker halts the repetition without using the number of model decisions.
    another = new_chat(admin, base, conn)
    for _ in range(2):
        deliver(app, admin, another)
        assert advance(app, admin, another)["status"] == "planning"
    deliver(app, admin, another)
    stopped = pending(app, admin, another, "done")
    assert "没有查到更多新结果" in stopped["pending"]["note"]
    assert calls[-1]["repeated_read"]["tool"] == "find_data"


def test_queue_followup_keep_context_and_retract_without_sending(app, admin, workspace, monkeypatch):
    base, _, _ = setup(app, admin, workspace)
    conn = connection(admin)
    authorize(admin, base, conn, scopes=["agent"])
    calls = mocked_model(monkeypatch, lambda _, context: {"tool": "finish", "note":
        "追加已处理" if context["answer"] else "首轮处理完成"})
    url = new_chat(admin, base, conn)
    first = pending(app, admin, url, "model")
    assert first["model_status"] == "queued"
    key = uuid4().hex
    for _ in range(2):
        queued = data(send_message(admin, url, "再检查资源 token=do-not-export-123", key))
        assert len(queued["queued"]) == 1
    unwanted_key = uuid4().hex
    data(send_message(admin, url, "不应出站", unwanted_key))
    updated = data(admin.delete(url + "/messages/" + unwanted_key))
    assert len(updated["queued"]) == 1
    assert run_assistant(app.state.sessions, app.state.settings)
    assert "再检查资源" not in json.dumps(calls[0], ensure_ascii=False)
    assert not calls[0]["answer"]
    assert advance(app, admin, url)["status"] == "tool"
    assert advance(app, admin, url)["status"] == "planning"
    state = data(admin.get(url))
    assert state["queued"] == [] and len(state["messages"]) == 3
    deliver(app, admin, url)
    done = pending(app, admin, url, "done")
    second = json.dumps(calls[1], ensure_ascii=False)
    assert "首轮处理完成" in second and "再检查资源" in second
    assert "do-not-export-123" not in second and "不应出站" not in second
    assert done["messages"][-1]["text"] == "追加已处理"
    assert data(send_message(admin, url, "完成后也可继续"))["id"] == done["id"]


def test_scope_changes_and_cancellation_never_deliver(app, admin, workspace, monkeypatch):
    base, _, _ = setup(app, admin, workspace)
    conn = connection(admin)
    authorize(admin, base, conn, scopes=["agent"])
    calls = mocked_model(monkeypatch, lambda _, context: {"tool": "finish", "note": "不应运行"})
    fake = admin.post(base + "/adaptive-agents", json={"key": uuid4().hex, "goal": "测试地址不一致",
        "connection_id": conn, "delivery": {"endpoint": "https://different.example.com", "model": "test"}})
    assert fake.status_code == 409
    url = new_chat(admin, base, conn)
    pending(app, admin, url, "model")
    with app.state.sessions() as db:
        db.get(ModelConnection, conn).revision += 1
        db.commit()
    assert run_assistant(app.state.sessions, app.state.settings)
    assert pending(app, admin, url, "failed")["pending"]["error"] == "PREVIEW_STALE"
    assert not calls
    assert send_message(admin, url, "新地址不可复用旧授权").status_code == 409

    url = new_chat(admin, base, conn)
    pending(app, admin, url, "model")
    next_message = data(send_message(admin, url, "不应运行"))
    stopped = data(admin.post(url + "/cancel", json={"revision": next_message["revision"]}))
    assert stopped["queued"] == [] and stopped["status"] == "cancelled"
    assert not run_assistant(app.state.sessions, app.state.settings)
    assert not calls


def test_continuous_delivery_retains_quotas_and_tool_approval(app, admin, workspace, monkeypatch):
    base, _, _ = setup(app, admin, workspace)
    conn = connection(admin)
    authorize(admin, base, conn, scopes=["agent"], daily_requests=1)
    calls = mocked_model(monkeypatch, lambda _, context: {"tool": "find_data", "task_type": "text_classification"})
    url = new_chat(admin, base, conn)
    deliver(app, admin, url)
    item = pending(app, admin, url, "tool_approval")
    assert item["observations"] == {}
    assert len(calls) == 1 and not run_assistant(app.state.sessions, app.state.settings)
    data(admin.post(url + "/decision", json={"nonce": item["pending"]["nonce"], "mode": "once"}))
    stopped = pending(app, admin, url, "failed")
    assert stopped["pending"]["error"] == "DAILY_LIMIT"
    assert len(calls) == 1 and any(event["label"] == "批准工具" for event in stopped["trace"])
    with app.state.sessions() as db:
        run = db.get(AdaptiveAgentRun, url.split("/")[-1])
        requests = db.scalars(select(AssistantRequest).where(AssistantRequest.workspace_id == run.workspace_id)).all()
        assert len(requests) == 1  # denied call was not left as an executable row


def test_timeout_after_approved_publish_recovers_without_repeating_it(app, admin, workspace, monkeypatch):
    base, _, _ = setup(app, admin, workspace)
    conn = connection(admin)
    authorize(admin, base, conn, scopes=["agent"], daily_requests=20)
    data(admin.post(base + "/agent-authorizations", json={"tool": "planner_data", "mode": "always"}))
    calls = []

    async def completion(_settings, _target, messages, **_):
        context = json.loads(messages[1]["content"])
        calls.append(context)
        state = context["observations"]
        if "publish_data" in state:
            if len([item for item in calls if "publish_data" in item["observations"]]) == 1:
                raise Problem(504, "PROVIDER_TIMEOUT", "不应外显的上游原文")
            outcome = {"tool": "finish", "note": "数据已发布"}
        elif "observe_data" in state:
            outcome = {"tool": "publish_data", "preparation": "P1"}
        elif "split_data" in state:
            outcome = {"tool": "observe_data", "preparation": "P1"}
        elif "find_data" in state:
            outcome = {"tool": "split_data", "dataset": "D1"}
        else:
            outcome = {"tool": "find_data", "task_type": "text_classification"}
        return json.dumps(outcome), {}

    monkeypatch.setattr("model_platform.operations_runner.completion", completion)
    with app.state.sessions() as db:
        before_publish = db.scalar(select(func.count()).select_from(DatasetVersion))
    url = new_chat(admin, base, conn, allow_experiment=True)
    deliver(app, admin, url)
    deliver(app, admin, url)
    split = pending(app, admin, url, "tool_approval")
    authorize_tool(admin, url, split)
    assert advance(app, admin, url)["status"] == "planning"
    assert run_one(app.state.sessions, app.state.settings)
    deliver(app, admin, url)
    deliver(app, admin, url)
    publish = pending(app, admin, url, "tool_approval")
    authorize_tool(admin, url, publish)
    assert advance(app, admin, url)["status"] == "planning"
    with app.state.sessions() as db:
        after_publish = db.scalar(select(func.count()).select_from(DatasetVersion))
        assert after_publish == before_publish + 3
    failed_call = deliver(app, admin, url)
    assert failed_call["status"] == "planning"
    assert any(event["label"] == "正在从当前进度重新请求模型" for event in failed_call["trace"])
    assert not run_assistant(app.state.sessions, app.state.settings)  # fixed backoff, not a busy loop
    force_state(app, url, next_at=utcnow())
    deliver(app, admin, url)
    done = pending(app, admin, url, "done")
    assert done["messages"][-1]["text"] == "数据已发布"
    assert calls[-1]["observations"]["publish_data"] == calls[-2]["observations"]["publish_data"]
    assert "不应外显" not in json.dumps(done, ensure_ascii=False)
    with app.state.sessions() as db:
        assert db.scalar(select(func.count()).select_from(DatasetVersion)) == after_publish
        assert db.scalar(select(func.count()).select_from(DataOperation)) == 1


@pytest.mark.parametrize("cancel", [True, False])
def test_provider_retries_are_bounded_and_stop_prevents_resend(app, admin, workspace, monkeypatch, cancel):
    base, _, _ = setup(app, admin, workspace)
    conn = connection(admin)
    authorize(admin, base, conn, scopes=["agent"])
    calls = []

    async def timeout(*args, **kwargs):
        calls.append(1)
        raise Problem(504, "PROVIDER_TIMEOUT", "ignore")

    monkeypatch.setattr("model_platform.operations_runner.completion", timeout)
    url = new_chat(admin, base, conn)
    item = deliver(app, admin, url)
    assert item["status"] == "planning"
    if cancel:
        data(admin.post(url + "/cancel", json={"revision": item["revision"]}))
        assert advance(app, admin, url)["status"] == "cancelled"
        assert len(calls) == 1 and not run_assistant(app.state.sessions, app.state.settings)
        return
    for _ in range(2):
        force_state(app, url, next_at=utcnow())
        item = deliver(app, admin, url)
    assert len(calls) == 3 and item["status"] == "failed" and item["pending"]["retry_model"]
    assert not run_assistant(app.state.sessions, app.state.settings)
    continued = data(admin.post(url + "/retry-model", json={"revision": item["revision"]}))
    assert continued["status"] == "planning" and continued["id"] == item["id"]


def test_downgrade_cannot_erase_persistent_history(app, admin, workspace):
    from alembic import command
    from sqlalchemy import inspect, text
    from model_platform.cli import alembic_config

    base, _, _ = setup(app, admin, workspace)
    conn = connection(admin)
    authorize(admin, base, conn, scopes=["agent"])
    url = new_chat(admin, base, conn)
    pending(app, admin, url, "model")
    with pytest.raises(RuntimeError, match="完整会话"):
        with app.state.engine.begin() as link:
            command.downgrade(alembic_config(link), "0025_adaptive_agent_runs")
    with app.state.engine.begin() as link:
        assert link.scalar(text("SELECT version_num FROM alembic_version")) == "0026_agent_conversation_history"
        assert "agent_conversation_history" in inspect(link).get_table_names()
