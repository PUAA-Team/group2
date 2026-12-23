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
            assert "list_datasets" not in obs and "list_datasets" in ctx["historical_observations"]
            return {"tool": "submit_job", "job": ctx["historical_observations"]["create_train"]["job"]}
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


def test_split_publish_submit_observe_timeout_tracks_real_queue_and_worker(app, admin, workspace, monkeypatch):
    """The model's premature success text cannot hide a fresh nonterminal receipt."""
    from datetime import timedelta
    from model_platform.assistant_models import AdaptiveAgentRun
    from model_platform.database import utcnow
    from model_platform.operations_runner import run_one
    from test_jobs import node_client

    base, _, original = setup(app, admin, workspace)
    target = configure(admin, base)

    def choose(n, ctx):
        obs = ctx["observations"]
        if n == 1:
            return {"tool": "lookup_data", "query": "流程测试语料", "version": 1}
        if n == 2:
            return {"tool": "split_data", "dataset": obs["lookup_data"]["items"][0]["ref"]}
        if n == 3:
            return {"tool": "observe_data", "preparation": obs["split_data"]["preparation"]}
        if n == 4:
            return {"tool": "publish_data", "preparation": obs["split_data"]["preparation"]}
        if n == 5:
            return {"tool": "find_models", "task_type": "text_classification"}
        if n == 6:
            split = {row["partition"]: row for row in obs["publish_data"]["items"]}
            assert set(split) == {"train", "validation", "test"}
            assert sum(row["samples"] for row in split.values()) == 24
            return {"tool": "create_train", "dataset": split["train"]["ref"],
                    "model": obs["find_models"]["items"][0]["ref"]}
        if n == 7:
            return {"tool": "submit_job", "job": obs["create_train"]["job"]}
        if n in {8, 10, 12}:
            return {"tool": "observe_job", "job": (obs.get("create_train") or ctx["historical_observations"]["create_train"])["job"]}
        if n in {9, 11, 13}:
            last = obs["observe_job"][(obs.get("create_train") or ctx["historical_observations"]["create_train"])["job"]]
            assert last["status"] == "wait_timeout"
            # Deliberately untrustworthy planner text; platform has the latest actual status.
            return {"tool": "finish", "note": "训练已启动并且圆满完成"}
        raise AssertionError(n)

    mocked_model(monkeypatch, choose)
    url = new_chat(admin, base, target, goal="请对流程测试语料 v1 完成划分和训练", allow_experiment=True)

    def approved(tool):
        state = pending(app, admin, url, "tool_approval")
        approve_once(admin, url, state, tool)
        return advance(app, admin, url)

    def time_out_and_finish():
        deliver(app, admin, url)
        state = pending(app, admin, url, "waiting_tool")
        with app.state.sessions() as db:
            run = db.get(AdaptiveAgentRun, url.split("/")[-1])
            run.pending = {**run.pending, "until": (utcnow() - timedelta(seconds=1)).isoformat()}
            db.commit()
        assert advance(app, admin, url)["status"] == "planning"
        deliver(app, admin, url)
        return pending(app, admin, url, "done")

    with node_client(app, admin, workspace) as worker:
        deliver(app, admin, url)
        deliver(app, admin, url)
        approved("split_data")
        assert run_one(app.state.sessions, app.state.settings)
        deliver(app, admin, url)
        deliver(app, admin, url)
        approved("publish_data")
        deliver(app, admin, url)
        deliver(app, admin, url)
        approved("create_train")
        assert count(app, JobSubmission) == 0
        deliver(app, admin, url)
        approved("submit_job")
        with app.state.sessions() as db:
            job = db.scalar(select(Job))
            job_id = job.id
            version = db.get(DatasetVersion, job.dataset_version_id)
            assert version.id != original["dataset_version_id"] and version.provenance["partition"] == "train"
            assert job.status == "queued"
        assert count(app, JobSubmission) == 1
        done = time_out_and_finish()
        assert "超时" in done["messages"][-1]["text"] and "排队" in done["messages"][-1]["text"]
        assert "圆满完成" not in done["messages"][-1]["text"]

        lease = data(worker.post("/api/worker/v1/claim", json={}))
        assert lease["job_id"] == job_id
        assert data(admin.get(base + "/jobs/" + job_id))["status"] == "preparing"
        data(send_message(admin, url, "这个任务有没有开始？"))
        done = time_out_and_finish()
        assert "准备" in done["messages"][-1]["text"] and "圆满完成" not in done["messages"][-1]["text"]

        route = "/api/worker/v1/executions/" + lease["execution_id"]
        data(worker.post(route + "/events", json={"seq": 1, "type": "started", "payload": {}}))
        assert data(admin.get(base + "/jobs/" + job_id))["status"] == "running"
        data(send_message(admin, url, "现在还在运行吗？"))
        done = time_out_and_finish()
        assert "运行中" in done["messages"][-1]["text"] and "圆满完成" not in done["messages"][-1]["text"]
        assert count(app, JobSubmission) == 1


def test_segmentation_projection_marks_validation_and_omits_raw_samples():
    from types import SimpleNamespace
    from model_platform.services.agent_read_tools import _result
    from model_platform.services.direct_agent_tools import _metric_receipt

    result = {"mean_iou": .63, "foreground_iou": .52, "foreground_dice": .684,
              "validation_samples": 4, "valid_pixels": 100, "segmentation_examples": ["private pixel data"]}
    job = SimpleNamespace(result=result, kind="train", status="succeeded",
                          snapshot={"task_type": "image_segmentation"},
                          output_model_version_id=None, artifact_key=None)
    observation = _metric_receipt(job)
    row = _result(None, "J1", job)
    assert row["basis"] == "validation" and row["metrics"]["mean_iou"] == .63
    assert observation["foreground_dice"] == .684 and observation["valid_pixels"] == 100
    assert "segmentation_examples" not in observation and "segmentation_examples" not in row["metrics"]
    job.result = {**result, "validation_samples": 0}
    assert _result(None, "J1", job)["basis"] == "training"


def test_incompatible_worker_queued_job_returns_reason_and_stops_repeating(app, admin, workspace, monkeypatch):
    from test_lightweight_catalog import prepare
    from test_jobs import node_client
    base, _, _ = prepare(app, admin, workspace, "text_classification")
    target = configure(admin, base)
    def choose(n, ctx):
        obs = ctx["observations"]
        if n == 1:
            return {"tool": "find_data", "task_type": "text_classification"}
        if n == 2:
            return {"tool": "find_models", "task_type": "text_classification"}
        if n == 3:
            model = next(row for row in obs["find_models"]["items"] if row["trainer"] == "text-cnn-v1")
            return {"tool": "create_train", "dataset": obs["find_data"]["items"][0]["ref"],
                    "model": model["ref"]}
        if n == 4:
            return {"tool": "submit_job", "job": obs["create_train"]["job"]}
        if n > 5:
            observed = obs["observe_job"]["J1"]
            assert observed["job_status"] == "queued"
            assert observed["queue_reason"] == "等待兼容的 Worker 运行环境"
        return {"tool": "observe_job", "job": "J1"}
    calls = mocked_model(monkeypatch, choose)
    url = new_chat(admin, base, target, goal="用轻量 TextCNN 训练", allow_experiment=True)
    with node_client(app, admin, workspace) as worker:  # Only text-classifier-v1, not text-cnn-v1.
        for _ in range(2):
            deliver(app, admin, url)
        for tool in ("create_train", "submit_job"):
            deliver(app, admin, url)
            state = pending(app, admin, url, "tool_approval")
            approve_once(admin, url, state, tool)
            assert advance(app, admin, url)["status"] == "planning"
        deliver(app, admin, url)
        state = advance(app, admin, url)
        assert state["status"] in {"planning", "model"}  # Never a long waiting_tool.
        receipt = state["observations"]["observe_job"]["J1"]
        assert receipt["status"] == "pending" and receipt["wait_outcome"] == "blocked"
        assert receipt["queue_reason"] == "等待兼容的 Worker 运行环境"
        # An incompatible worker cannot claim; actual job is never changed by observation.
        with app.state.sessions() as db:
            job = db.scalar(select(Job))
            assert job.status == "queued" and job.snapshot["trainer_id"] == "text-cnn-v1"
        assert data(worker.post("/api/worker/v1/claim", json={})) is None
        # The exact repeated read circuit breaker terminates in this turn without waiting again.
        for _ in range(3):
            if state["status"] == "done":
                break
            deliver(app, admin, url)
            state = advance(app, admin, url)
        assert state["status"] == "done" and len(calls) <= 8
        assert any("等待兼容的 Worker" in message["text"] for message in state["messages"])
        assert count(app, JobSubmission) == 1


import pytest


@pytest.mark.parametrize(("legacy", "interrupt"), [(False, True), (True, True), (True, False)])
def test_observation_followup_and_old_wait_resume_without_changing_job(app, admin, workspace, monkeypatch, legacy, interrupt):
    from datetime import datetime, timedelta
    from model_platform.assistant_models import AdaptiveAgentRun
    from model_platform.database import utcnow, aware
    from model_platform.services.adaptive_agent import run_once, OBSERVATION_WAIT_SECONDS
    from test_jobs import node_client
    base, _, _ = setup(app, admin, workspace)
    target = configure(admin, base)

    def choose(n, ctx):
        obs = ctx["observations"]
        if n == 1:
            return {"tool": "find_data", "task_type": "text_classification"}
        if n == 2:
            return {"tool": "find_models", "task_type": "text_classification"}
        if n == 3:
            return {"tool": "create_train", "dataset": obs["find_data"]["items"][0]["ref"],
                    "model": obs["find_models"]["items"][0]["ref"]}
        if n == 4:
            return {"tool": "submit_job", "job": obs["create_train"]["job"]}
        if n == 5:
            return {"tool": "observe_job", "job": "J1"}
        if interrupt:
            assert ctx["current_request"] == "先回答我现在有没有开始"
            assert ctx["historical_observations"]["observe_job"]["J1"]["wait_outcome"] == "interrupted"
            return {"tool": "finish", "note": "上一条状态已返回，本次继续。"}
        assert obs["observe_job"]["J1"]["wait_outcome"] == "legacy_wait"
        return {"tool": "finish", "note": "训练成功完成"}

    mocked_model(monkeypatch, choose)
    url = new_chat(admin, base, target, goal="训练一次", allow_experiment=True)
    with node_client(app, admin, workspace):
        for _ in range(2):
            deliver(app, admin, url)
        for tool in ("create_train", "submit_job"):
            deliver(app, admin, url)
            approve_once(admin, url, pending(app, admin, url, "tool_approval"), tool)
            advance(app, admin, url)
        deliver(app, admin, url)
        wait = pending(app, admin, url, "waiting_tool")
        assert any("短暂查看进展" in message["text"] for message in wait["messages"])
        assert 0 <= (datetime.fromisoformat(wait["pending"]["until"]) - utcnow()).total_seconds() <= OBSERVATION_WAIT_SECONDS
        with app.state.sessions() as db:
            run = db.get(AdaptiveAgentRun, url.split("/")[-1])
            assert (aware(run.next_at) - utcnow()).total_seconds() <= 3
            if legacy:
                old = dict(run.pending)
                old.pop("short_wait")
                old["until"] = (utcnow() + timedelta(hours=12)).isoformat()
                run.pending = old
            if not interrupt:
                # Simulate the next normally due scheduling tick. No deadline mutation.
                run.next_at = utcnow() - timedelta(seconds=1)
            db.commit()
        if interrupt:
            state = data(send_message(admin, url, "先回答我现在有没有开始"))
            assert state["queued"][0]["text"] == "先回答我现在有没有开始"
            # HTTP submit wakes the normal scheduler, without a test-only forced deadline.
            with app.state.sessions() as db:
                assert aware(db.get(AdaptiveAgentRun, url.split("/")[-1]).next_at) <= utcnow()
        assert run_once(app.state.sessions, app.state.settings)
        state = data(admin.get(url))
        assert state["status"] == "planning" and state["queued"] == []
        assert state["observations"]["observe_job"]["J1"]["job_status"] == "queued"
        assert any("任务没有因结束观察而被取消" in message["text"] for message in state["messages"])
        deliver(app, admin, url)
        done = pending(app, admin, url, "done")
        if not interrupt:
            assert "排队" in done["messages"][-1]["text"] and "训练成功完成" not in done["messages"][-1]["text"]
        with app.state.sessions() as db:
            assert db.scalar(select(Job)).status == "queued"
        assert count(app, JobSubmission) == 1


def test_finished_training_to_retrain_requires_fresh_goal_and_parameters(app, admin, workspace, monkeypatch):
    """Old directory and success cannot be the answer to a new draft/configuration request."""
    from test_direct_agent_tools import finish_worker
    from test_jobs import node_client

    base, _, _ = setup(app, admin, workspace)
    target = configure(admin, base)
    requests = ["列出目录", "选一个语料训练", "再训练提高效果", "我不懂参数，你决定", "提交新任务"]
    saved = {}

    def choose(n, ctx):
        obs = ctx["observations"]
        history = ctx.get("historical_observations", {})
        if n == 1:
            return {"tool": "list_datasets"}
        if n == 2:
            return {"tool": "finish", "note": "目录已展示"}
        if n == 3:
            assert ctx["goal"] == ctx["current_request"] == requests[1]
            assert obs == {} and "list_datasets" in history
            return {"tool": "find_data", "task_type": "text_classification"}
        if n == 4:
            return {"tool": "find_models", "task_type": "text_classification"}
        if n == 5:
            saved.update(dataset=obs["find_data"]["items"][0]["ref"], model=obs["find_models"]["items"][0]["ref"])
            return {"tool": "create_train", **saved, "epochs": 3, "batch_size": 8}
        if n == 6:
            assert obs["create_train"]["configuration"]["epochs"] == 3
            return {"tool": "submit_job", "job": "J1"}
        if n == 7:
            return {"tool": "observe_job", "job": "J1"}
        if n == 8:
            assert obs["observe_job"]["J1"]["status"] == "succeeded"
            return {"tool": "finish", "note": "已完成训练"}
        if n == 9:
            assert ctx["goal"] == requests[2] and not obs
            assert history["observe_job"]["J1"]["configuration"]["epochs"] == 3
            return {"tool": "ask", "question": "你希望如何调整训练参数？"}
        if n == 10:
            assert ctx["goal"] == requests[3] and not obs
            assert requests[2] in ctx["recent_user_requests"]
            old = history["observe_job"]["J1"]
            assert old["configuration"]["epochs"] == 3 and old["metrics"]["accuracy"] == .75
            return {"tool": "create_train", "dataset": old["dataset"], "model": old["model"], "epochs": 12, "batch_size": 16}
        if n == 11:
            assert obs["create_train"]["job"] == "J2"
            assert obs["create_train"]["configuration"]["epochs"] == 12
            assert "list_datasets" not in obs and "observe_job" not in obs
            return {"tool": "finish", "note": "历史数据集目录已展示"}
        if n == 12:
            assert ctx["goal"] == requests[4] and not obs
            draft = history["create_train"]
            assert draft["job"] == "J2" and draft["configuration"]["batch_size"] == 16
            assert history["observe_job"]["J1"]["status"] == "succeeded"
            return {"tool": "submit_job", "job": draft["job"]}
        assert obs["submit_job"]["job"] == "J2"
        return {"tool": "finish", "note": "已完成旧训练"}

    mocked_model(monkeypatch, choose)
    url = new_chat(admin, base, target, goal=requests[0], allow_experiment=True)

    def approve(tool):
        deliver(app, admin, url)
        approve_once(admin, url, pending(app, admin, url, "tool_approval"), tool)
        advance(app, admin, url)

    deliver(app, admin, url); deliver(app, admin, url)
    pending(app, admin, url, "done")
    data(send_message(admin, url, requests[1]))
    with node_client(app, admin, workspace) as worker:
        deliver(app, admin, url); deliver(app, admin, url)
        approve("create_train"); approve("submit_job")
        finish_worker(worker, training=True)
        deliver(app, admin, url); deliver(app, admin, url)
        pending(app, admin, url, "done")
    data(send_message(admin, url, requests[2]))
    deliver(app, admin, url)
    pending(app, admin, url, "input")
    data(send_message(admin, url, requests[3]))
    approve("create_train")
    deliver(app, admin, url)
    state = pending(app, admin, url, "done")
    assert "尚未提交" in state["messages"][-1]["text"] and count(app, JobSubmission) == 1
    data(send_message(admin, url, requests[4]))
    approve("submit_job")
    deliver(app, admin, url)
    state = pending(app, admin, url, "done")
    assert "进入队列" in state["messages"][-1]["text"]
    with app.state.sessions() as db:
        jobs = list(db.scalars(select(Job).order_by(Job.created_at)))
        assert [(j.status, j.config["epochs"], j.config["batch_size"]) for j in jobs] == [
            ("succeeded", 3, 8), ("queued", 12, 16)]
        assert jobs[0].dataset_version_id == jobs[1].dataset_version_id


def test_parameter_advice_survives_card_without_allowing_unverified_metric(app, admin, workspace, monkeypatch):
    base, _, _ = setup(app, admin, workspace)
    target = configure(admin, base)

    def choose(n, ctx):
        if n in {1, 3}:
            return {"tool": "list_datasets"}
        if n == 2:
            # Reproduces the former guard: numeric free text after the card is suppressed.
            return {"tool": "finish", "note": "建议训练12轮，准确率99.99%"}
        assert "training_advice" in next(tool for tool in ctx["tools"] if tool["tool"] == "finish")
        return {"tool": "finish", "note": "准确率99.99%",
                "training_advice": {"epochs": 12, "batch_size": 16}}

    mocked_model(monkeypatch, choose)
    url = new_chat(admin, base, target, goal="查看数据，给训练建议")
    deliver(app, admin, url); deliver(app, admin, url)
    first = pending(app, admin, url, "done")["messages"][-1]["text"]
    assert "12" not in first and "99.99" not in first
    data(send_message(admin, url, "请重新查看后建议轮数"))
    deliver(app, admin, url); deliver(app, admin, url)
    note = pending(app, admin, url, "done")["messages"][-1]["text"]
    assert "建议训练参数（尚未应用）：训练轮数 12，批次大小 16" in note
    assert "99.99" not in note
    assert count(app, Job) == 0
