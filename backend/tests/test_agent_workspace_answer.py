"""An authorized workspace fact appears in the chat, but never in provider history."""
import json

from model_platform.assistant_models import AdaptiveAgentRun
from model_platform.models import Workspace
from test_adaptive_agent import advance, pending
from test_agent_conversation import deliver, mocked_model, new_chat, send_message
from test_agent_workflows import setup
from test_device_purposes import data
from test_direct_agent_tools import approve_once
from test_unified_agent import configure

EMPTY_NOTE = "平台已显示当前空间信息。"


def current(name):
    return f"你当前所在的工作空间是「{name}」。"


def test_current_space_is_a_local_authoritative_chat_answer(app, admin, workspace, monkeypatch):
    base, _, _ = setup(app, admin, workspace)
    target = configure(admin, base)
    other = data(admin.post("/api/v1/workspaces", json={"name": "不可混入的第二空间"}), 201)["id"]
    with app.state.sessions() as db:
        db.get(Workspace, workspace).name = "苍蓝只本地显示"
        assert db.get(Workspace, other).name != "苍蓝只本地显示"
        db.commit()

    def choose(n, context):
        if n in {1, 3}:
            return {"tool": "platform_info", "topic": "workspace", "limit": 5}
        assert context["observations"]["platform_info"] == {"topic": "workspace", "total": 1, "shown": 1}
        return {"tool": "finish", "note": EMPTY_NOTE}
    calls = mocked_model(monkeypatch, choose)
    url = new_chat(admin, base, target, goal="我在哪个空间")
    deliver(app, admin, url)
    state = pending(app, admin, url, "tool_approval")
    assert "苍蓝只本地显示" not in json.dumps(state["messages"], ensure_ascii=False)
    approve_once(admin, url, state, "platform_info")
    state = advance(app, admin, url)
    assert state["messages"][-1]["text"] == current("苍蓝只本地显示")
    with app.state.sessions() as db:
        persisted = db.get(AdaptiveAgentRun, url.rsplit("/", 1)[-1])
        assert current("苍蓝只本地显示") not in [item["text"] for item in persisted.memory["messages"]]
        assert persisted.memory["local_messages"][-1]["text"] == current("苍蓝只本地显示")
    deliver(app, admin, url)
    result = pending(app, admin, url, "done")
    assert result["pending"]["note"] == current("苍蓝只本地显示")
    assert [item["text"] for item in result["messages"] if item["role"] == "assistant"] == [current("苍蓝只本地显示")]
    with app.state.sessions() as db:
        db.get(Workspace, workspace).name = "工作空间改了名字"
        db.commit()
    data(send_message(admin, url, "再查我现在的空间"))
    deliver(app, admin, url)
    again = pending(app, admin, url, "tool_approval")
    approve_once(admin, url, again, "platform_info")
    advance(app, admin, url)
    deliver(app, admin, url)
    result = pending(app, admin, url, "done")
    assert result["messages"][-1]["text"] == current("工作空间改了名字")
    outbound = json.dumps(calls, ensure_ascii=False)
    assert all(name not in outbound for name in ("苍蓝只本地显示", "工作空间改了名字", "不可混入的第二空间"))
    assert EMPTY_NOTE not in [item["text"] for item in result["messages"]]


def test_current_space_does_not_replace_summary_of_another_approved_tool(app, admin, workspace, monkeypatch):
    base, _, _ = setup(app, admin, workspace)
    target = configure(admin, base)
    data(admin.post(base + "/agent-authorizations", json={"tool": "workspace", "mode": "always", "limit": 5}))
    calls = mocked_model(monkeypatch, lambda n, context: [
        {"tool": "platform_info", "topic": "workspace", "limit": 5},
        {"tool": "find_data"},
        {"tool": "finish", "note": "可用数据也已经查到，见对应的数据卡片。"},
    ][n - 1])
    url = new_chat(admin, base, target, goal="查当前空间及它的可用数据")
    for _ in range(3):
        deliver(app, admin, url)
        advance(app, admin, url)
    result = pending(app, admin, url, "done")
    assert result["messages"][-2]["text"] == current("开发空间")
    assert result["messages"][-1]["text"] == "可用数据也已经查到，见对应的数据卡片。"
    assert "开发空间" not in json.dumps(calls, ensure_ascii=False)
