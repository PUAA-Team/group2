"""Reproduce a live multi-turn pattern with an isolated DB and scripted provider."""
import json
from sqlalchemy import select

from model_platform.models import DatasetVersion
from model_platform.job_models import Job, JobSubmission
from test_agent_conversation import deliver, mocked_model, new_chat, send_message
from test_agent_workflows import FILE, setup
from test_adaptive_agent import advance, pending
from test_direct_agent_tools import approve_once, count
from test_device_purposes import data
from test_unified_agent import cards, configure


def test_live_search_then_train_uses_current_turn_receipt(app, admin, workspace, monkeypatch):
    base, _, _ = setup(app, admin, workspace)
    title = "隔离情感分析语料"
    first = data(admin.post(base + "/dataset-imports",
        data={"name": title, "task_type": "text_classification"},
        files={"file": ("train.csv", FILE, "text/csv")}), 201)
    latest = data(admin.post(base + "/datasets/" + first["dataset"]["id"] + "/versions",
        files={"file": ("test.csv", FILE + b"private fixture,a\n", "text/csv")}), 201)
    other = "/api/v1/workspaces/" + data(admin.post("/api/v1/workspaces", json={"name": "隔离目录"}), 201)["id"]
    data(admin.post(other + "/dataset-imports", data={"name": "不可见情感分析", "task_type": "text_classification"},
        files={"file": ("other.csv", FILE, "text/csv")}), 201)
    with app.state.sessions() as db:
        db.get(DatasetVersion, first["version"]["id"]).provenance = {"partition": "train"}
        db.get(DatasetVersion, latest["id"]).provenance = {"partition": "test"}
        db.commit()
    target = configure(admin, base)
    def choose(n, ctx):
        obs = ctx["observations"]
        if n == 1:
            return {"tool": "list_datasets"}
        if n == 2:
            assert obs["list_datasets"]["total_unit"] == "datasets"
            return {"tool": "finish", "note": "目录已展示。"}
        if n == 3:
            assert ctx["current_request"] == "找情感分析数据自己决定参数并训练"
            assert ctx["turn_observation_tools"] == []
            return {"tool": "find_data", "query": "情感分析", "partition": "train", "task_type": "text_classification"}
        if n == 4:
            found = obs["find_data"]
            assert found["total_unit"] == "versions" and found["total"] == 1
            assert found["items"][0]["version"] == 1 and found["items"][0]["partition"] == "train"
            assert ctx["turn_observation_tools"] == ["find_data"]
            return {"tool": "find_models", "task_type": "text_classification"}
        if n == 5:
            return {"tool": "create_train", "dataset": obs["find_data"]["items"][0]["ref"],
                    "model": obs["find_models"]["items"][0]["ref"]}
        if n == 6:
            assert obs["create_train"]["next_tool"] == "submit_job"
            # Deliberately scripted stale reply: never report an old directory as the answer.
            return {"tool": "finish", "note": "当前列出多个数据集"}
        if n == 7:
            assert ctx["current_request"] == "提交并启动训练"
            assert "找情感分析数据自己决定参数并训练" in ctx["recent_user_requests"]
            assert ctx["turn_observation_tools"] == []
            return {"tool": "submit_job", "job": obs["create_train"]["job"]}
        return {"tool": "finish", "note": "当前列出了多个数据集"}
    calls = mocked_model(monkeypatch, choose)
    url = new_chat(admin, base, target, goal="有哪些数据集？", allow_experiment=True)
    deliver(app, admin, url); deliver(app, admin, url)
    assert pending(app, admin, url, "done")["status"] == "done"
    data(send_message(admin, url, "找情感分析数据自己决定参数并训练"))
    for _ in range(3):
        deliver(app, admin, url)
    state = pending(app, admin, url, "tool_approval")
    assert count(app, Job) == 0
    approve_once(admin, url, state, "create_train")
    assert advance(app, admin, url)["status"] == "planning"
    deliver(app, admin, url)
    state = pending(app, admin, url, "done")
    assert "尚未提交" in state["messages"][-1]["text"] and count(app, JobSubmission) == 0
    data(send_message(admin, url, "提交并启动训练"))
    deliver(app, admin, url)
    state = pending(app, admin, url, "tool_approval")
    assert count(app, JobSubmission) == 0
    approve_once(admin, url, state, "submit_job")
    assert advance(app, admin, url)["status"] == "planning"
    deliver(app, admin, url)
    state = pending(app, admin, url, "done")
    assert "进入队列" in state["messages"][-1]["text"]
    with app.state.sessions() as db:
        job = db.scalar(select(Job))
        assert job.dataset_version_id == first["version"]["id"] and job.status == "queued"
        assert job.config["epochs"] == 3 and job.config["batch_size"] == 8
    assert title not in json.dumps(calls, ensure_ascii=False)
    assert "不可见情感分析" not in json.dumps(calls, ensure_ascii=False)


def test_suffix_lookup_original_priority_and_filters(app, admin, workspace, monkeypatch):
    base, _, _ = setup(app, admin, workspace)
    for title in ("隔离图形", "隔离图形数据集", "其他图形"):
        data(admin.post(base + "/dataset-imports", data={"name": title, "task_type": "text_classification"},
            files={"file": ("train.csv", FILE, "text/csv")}), 201)
    target = configure(admin, base)
    requests = [
        ("隔离图形数据集", 1, "text_classification", "exact", "隔离图形数据集"),
        ("其他图形数据集", 1, "text_classification", "exact", "其他图形"),
        ("其他图形数据集", 2, "text_classification", "none", None),
        ("其他图形数据集", 1, "image_classification", "none", None),
    ]
    def choose(n, ctx):
        if n > 1:
            assert ctx["observations"]["lookup_data"]["match"] == requests[n-2][3]
        if n <= len(requests):
            title, version, task, _, _ = requests[n-1]
            return {"tool": "lookup_data", "query": title, "version": version, "task_type": task}
        return {"tool": "finish", "note": "检查完毕"}
    mocked_model(monkeypatch, choose)
    url = new_chat(admin, base, target)
    for _ in range(len(requests)+1):
        deliver(app, admin, url)
    state = pending(app, admin, url, "done")
    views = cards(state, "datasets")
    assert [card["rows"][0]["title"] if card["rows"] else None for card in views] == [row[4] for row in requests]
