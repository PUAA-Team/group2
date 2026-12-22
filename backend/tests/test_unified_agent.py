"""Run model-selected tools through real API, policy, transactions and durable storage."""
from dataclasses import replace
import json

from sqlalchemy import select

from model_platform.data_models import DataOperation
from model_platform.job_models import Job, JobSubmission
from model_platform.models import Dataset, DatasetVersion
from model_platform.services.agent_graph import workflow
from test_adaptive_agent import advance, authorize_tool, pending
from test_agent_conversation import deliver, mocked_model, new_chat
from test_agent_workflows import FILE, setup
from test_assistants import authorize, connection
from test_device_purposes import data
from test_direct_agent_tools import count, finish_worker
from test_jobs import node_client, prepare

CATALOG_PROMPT = "有哪些可用数据集？"
TRAIN_NAME = "Sp1786-9000情感分类训练"
EVAL_NAME = "Sp1786-9000独立测试评估"
COMPARE_PROMPT = f"请查询 {TRAIN_NAME}的验证结果和 {EVAL_NAME}，比较并解释两者的区别。只查询，不要修改或提交任务。"
WRITE_TOOLS = {"split_data", "publish_data", "create_train", "create_eval", "submit_job"}


def configure(admin, base):
    target = connection(admin)
    authorize(admin, base, target, scopes=["agent"], daily_requests=100)
    for name in ("planner_data", "planner_jobs", "planner_models", "planner_resources"):
        data(admin.post(base + "/agent-authorizations", json={"tool": name, "mode": "always"}))
    return target


def cards(state, kind):
    return [item["payload"]["card"] for item in state["history"]["items"]
            if item["kind"] == "event" and item["payload"].get("card", {}).get("kind") == kind]


def results_snapshot(app, admin, workspace):
    base, spec = prepare(app, admin, workspace)
    independent = data(admin.post(base + "/dataset-imports",
        data={"name": "隔离测试语料", "task_type": "text_classification"},
        files={"file": ("eval.csv", FILE, "text/csv")}), 201)["version"]
    with app.state.sessions() as db:
        db.get(DatasetVersion, independent["id"]).provenance = {"partition": "test"}
        db.commit()
    train = data(admin.post(base + "/jobs", json={**spec, "name": TRAIN_NAME}), 201)
    with node_client(app, admin, workspace) as worker:
        data(admin.post(base + "/jobs/" + train["id"] + "/submit", headers={"If-Match": str(train["revision"])}))
        finish_worker(worker, training=True)
    with app.state.sessions() as db:
        trained = db.get(Job, train["id"]).output_model_version_id
        assert trained
    template = {**spec, "dataset_version_id": independent["id"], "model_version_id": trained,
                "name": EVAL_NAME, "kind": "evaluate"}
    evaluation = data(admin.post(base + "/jobs", json=template), 201)
    unrelated = data(admin.post(base + "/jobs", json={**template, "name": "123", "config": {"seed": 9}}), 201)
    other = data(admin.post(base + "/jobs", json={**template, "name": "同口径评估"}), 201)
    with app.state.sessions() as db:
        for row, result in [(train, {"accuracy": .4372, "validation_samples": 900, "secret": "not-outbound"}),
                            (evaluation, {"accuracy": .4288, "samples": 900}),
                            (other, {"accuracy": .5, "samples": 900}),
                            (unrelated, {"accuracy": .1})]:
            job = db.get(Job, row["id"])
            job.status, job.result = "succeeded", result
            if job.kind == "evaluate":
                job.snapshot = {"task_type": "text_classification", "dataset_sha256": db.get(DatasetVersion, job.dataset_version_id).sha256}
        db.commit()
    return base, spec, train, evaluation, other, unrelated


def test_catalog_two_pages_enumerate_versions_without_losing_first_page(app, admin, workspace, monkeypatch):
    base, _, original = setup(app, admin, workspace)
    app.state.settings = replace(app.state.settings, max_upload_bytes=1024 * 1024)
    data(admin.post(base + "/presets", json={"task_types": ["image_classification", "llm_sft"]}))
    for index in range(2):
        data(admin.post(base + "/dataset-imports", data={"name": f"页间分页夹具 {index}", "task_type": "text_classification"},
            files={"file": ("train.csv", FILE, "text/csv")}), 201)
    with app.state.sessions() as db:
        original_id = db.get(DatasetVersion, original["dataset_version_id"]).dataset_id
    data(admin.post(base + "/datasets/" + original_id + "/versions",
        files={"file": ("next.csv", FILE + b"added sample,b\n", "text/csv")}), 201)
    target = configure(admin, base)

    def choose(n, context):
        if n == 1:
            return {"tool": "find_data"}
        current = context["observations"]["find_data"]
        if n == 2:
            assert current["total"] == 7 and current["next_page"] == 2 and len(current["items"]) == 5
            return {"tool": "find_data", "page": current["next_page"]}
        first = context["prior_observations"][0]["receipt"]["items"]
        assert current["page"] == 2 and current["next_page"] is None and len(current["items"]) == 2
        assert len({row["ref"] for row in first + current["items"]}) == 7
        return {"tool": "finish", "note": "两个页面的可用版本。"}

    mocked_model(monkeypatch, choose)
    url = new_chat(admin, base, target, goal="请列出所有可用数据版本")
    for _ in range(3):
        deliver(app, admin, url)
    state = pending(app, admin, url, "done")
    pages = cards(state, "datasets")
    assert [(page["page"], page["total"], len(page["rows"])) for page in pages] == [(1, 7, 5), (2, 7, 2)]
    assert len({row["path"] for page in pages for row in page["rows"]}) == 6


def test_catalog_blank_category_and_aba_retains_both_observations(app, admin, workspace, monkeypatch):
    base, _, _ = setup(app, admin, workspace)
    app.state.settings = replace(app.state.settings, max_upload_bytes=1024 * 1024)
    data(admin.post(base + "/presets", json={"task_types": ["image_classification", "llm_sft"]}))
    target = configure(admin, base)
    calls = mocked_model(monkeypatch, lambda n, ctx: {"tool": "find_data"} if n == 1 else
                         {"tool": "finish", "note": "结果见平台卡片。"})
    url = new_chat(admin, base, target, goal=CATALOG_PROMPT, allow_experiment=True)
    deliver(app, admin, url)
    advance(app, admin, url)
    deliver(app, admin, url)
    state = pending(app, admin, url, "done")
    assert len(calls) == 2 and len(cards(state, "datasets")) == 1
    receipt = calls[1]["observations"]["find_data"]
    assert {"text_classification", "image_classification", "llm_sft"} <= {row["task_type"] for row in receipt["items"]}
    assert "流程测试语料" not in json.dumps(calls, ensure_ascii=False)
    assert "title" not in receipt["items"][0] and "id" not in receipt["items"][0]

    def alternating(n, ctx):
        if n == 3:
            assert ctx["prior_observations"][0]["receipt"]["task_type"] == "text_classification"
            assert ctx["observations"]["find_data"]["task_type"] == "image_classification"
        if n == 4:
            assert ctx["repeated_read"]["arguments"]["task_type"] == "text_classification"
        return {"tool": "find_data", "task_type": "text_classification" if n % 2 else "image_classification"}

    cycle = mocked_model(monkeypatch, alternating)
    url = new_chat(admin, base, target, goal="分别找文本和图像数据")
    for _ in range(4):
        deliver(app, admin, url)
        state = advance(app, admin, url)
    assert state["status"] == "done" and len(cycle) == 4
    assert {group["arguments"]["task_type"] for group in state["recent_receipts"]} == {"text_classification", "image_classification"}
    assert len(cards(state, "datasets")) == 2
    assert "没有查到更多新结果" in state["pending"]["note"]

    # An observation is fresh if the same query's result really changed,
    # even when it reverts to a value previously seen during this turn.
    recent = mocked_model(monkeypatch, lambda n, ctx: {"tool": "find_data", "task_type": "text_classification"}
                          if n <= 3 else {"tool": "finish", "note": "已核对变化。"})
    url = new_chat(admin, base, target, goal="持续核对一次变化")
    for diff in (0, 1, -1):
        deliver(app, admin, url)
        with app.state.sessions() as db:
            version = db.scalar(select(DatasetVersion).join(Dataset).where(Dataset.task_type == "text_classification").order_by(DatasetVersion.id))
            version.sample_count += diff
            db.commit()
        assert advance(app, admin, url)["status"] == "planning"
    deliver(app, admin, url)
    assert pending(app, admin, url, "done")["pending"]["note"] == "已核对变化。"
    assert all("repeated_read" not in payload for payload in recent)


def test_named_validation_and_independent_evaluation_are_grounded_not_recent_list(app, admin, workspace, monkeypatch):
    base, _, _, _, _, _ = results_snapshot(app, admin, workspace)
    target = configure(admin, base)
    def choose(n, ctx):
        assert not WRITE_TOOLS & {row["tool"] for row in ctx["tools"]}
        if n == 1:
            return {"tool": "lookup_jobs", "query": TRAIN_NAME, "kind": "train"}
        if n == 2:
            assert ctx["observations"]["lookup_jobs"]["match"] == "exact"
            return {"tool": "read_job_result", "job": "R1"}
        if n == 3:
            assert ctx["observations"]["read_job_result"]["metrics"]["accuracy"] == .4372
            return {"tool": "lookup_jobs", "query": EVAL_NAME, "kind": "evaluate"}
        if n == 4:
            return {"tool": "compare_job_results", "jobs": ["R1","R2"]}
        assert ctx["observations"]["compare_job_results"]["items"][1]["basis"] == "test"
        return {"tool": "finish", "note": "我估计是 99.99%。"}
    calls = mocked_model(monkeypatch, choose)
    url = new_chat(admin, base, target, goal=COMPARE_PROMPT, allow_experiment=True)
    for _ in range(5):
        deliver(app, admin, url)
        state = advance(app, admin, url)
    assert state["status"] == "done" and count(app, JobSubmission) == 1 and len(calls) == 5
    found = cards(state, "results")[0]["rows"][0]
    assert found["basis"] == "validation" and found["metrics"]["accuracy"] == .4372
    card = cards(state, "comparison")[0]
    assert card["code"] == "different_protocols_linked" and [row["title"] for row in card["rows"]] == [TRAIN_NAME, EVAL_NAME]
    assert all(row["title"] != "123" for card in cards(state, "jobs") for row in card["rows"])
    assert "99.99" not in state["messages"][-1]["text"] and "not-outbound" not in json.dumps(calls)

    # Check both success and rejection of the existing evaluator's compatibility rules.
    def comparative(n, ctx):
        if n < 4:
            return {"tool": "lookup_jobs", "query": (EVAL_NAME, "同口径评估", "123")[n - 1], "kind": "evaluate"}
        if n < 6:
            return {"tool": "compare_job_results", "jobs": ["R1", "R2" if n == 4 else "R3"]}
        return {"tool": "finish", "note": "核对完成。"}
    mocked_model(monkeypatch, comparative)
    url = new_chat(admin, base, target, goal="核对两项评估的口径，再排查另一项")
    for _ in range(6):
        deliver(app, admin, url)
        state = advance(app, admin, url)
    aligned, rejected = cards(state, "comparison")
    assert aligned["code"] == "compatible" and rejected["code"] == "INCOMPARABLE_EVALUATIONS"
    assert round(aligned["rows"][1]["deltas"]["accuracy"], 4) == .0712


def test_one_model_can_choose_different_order_and_two_training_variants(app, admin, workspace, monkeypatch):
    base, _, _ = setup(app, admin, workspace)
    target = configure(admin, base)
    with app.state.sessions() as db:
        # Keep an independent evaluation candidate available before any write.
        versions = db.scalars(select(DatasetVersion).order_by(DatasetVersion.created_at.desc())).all()
        versions[0].provenance = {"partition": "test"}
        db.commit()
    def choose(n, ctx):
        obs = ctx["observations"]
        if "find_resources" not in obs:
            return {"tool": "find_resources", "device": "cpu"}
        if "find_models" not in obs:
            return {"tool": "find_models", "task_type": "text_classification"}
        if "find_data" not in obs:
            return {"tool": "find_data", "task_type": "text_classification"}
        models = obs["find_models"]["items"]
        datasets = obs["find_data"]["items"]
        train = next(row["ref"] for row in datasets if row["partition"] == "unassigned")
        test = next(row["ref"] for row in datasets if row["partition"] == "test")
        if "create_train" not in obs:
            return {"tool": "create_train", "dataset": train, "model": models[0]["ref"], "epochs": 1}
        observed = obs.get("observe_job", {})
        if "J1" not in observed:
            if "submit_job" not in obs:
                return {"tool": "submit_job", "job": "J1"}
            return {"tool": "observe_job", "job": "J1"}
        if "create_eval" not in obs:
            return {"tool": "create_eval", "training": "J1", "dataset": test}
        if "J2" not in observed:
            if obs["submit_job"]["job"] != "J2":
                return {"tool": "submit_job", "job": "J2"}
            return {"tool": "observe_job", "job": "J2"}
        if obs["create_train"]["job"] != "J3":
            return {"tool": "create_train", "dataset": train, "model": models[0]["ref"], "epochs": 2}
        return {"tool": "finish", "note": "独立评估完成，另一个对照草稿尚未提交。"}

    mocked_model(monkeypatch, choose)
    url = new_chat(admin, base, target, goal="先核对CPU再运行训练和独立评估，然后准备不同轮次对照", allow_experiment=True)
    with node_client(app, admin, workspace) as worker:
        for _ in range(20):
            deliver(app, admin, url)
            state = advance(app, admin, url)
            if state["status"] == "tool_approval":
                assert not state["pending"]["reusable"]
                pending_tool = state["pending"]["tool"]
                before = count(app, JobSubmission)
                workflow.cache_clear()
                unchanged = data(admin.get(url))
                assert unchanged["pending"]["nonce"] == state["pending"]["nonce"]
                assert count(app, JobSubmission) == before
                if pending_tool == "create_train" and "create_train" not in state["observations"]:
                    assert count(app, Job) == 0
                authorize_tool(admin, url, unchanged)
                state = advance(app, admin, url)
                if pending_tool == "submit_job":
                    submit = state["observations"]["submit_job"]
                    assert submit["status"] == "queued"
                    with app.state.sessions() as db:
                        row = db.scalar(select(JobSubmission).order_by(JobSubmission.submitted_at.desc()).limit(1))
                        persisted_job = row.job_id
                    workflow.cache_clear()
                    again = data(admin.get(url))
                    assert count(app, JobSubmission) == before + 1
                    receipts = [entry for entry in again["trace"] if entry["label"] == "收到平台回执"
                                and entry.get("tool") == "submit_job" and entry["value"]["job"] == submit["job"]]
                    assert len(receipts) == 1 and receipts[0]["links"][0]["path"] == "/runs/" + persisted_job
                    finish_worker(worker, training=submit["kind"] == "train")
            if state["status"] == "done":
                break
    assert state["status"] == "done"
    assert [state["observations"][key]["job"] for key in ("create_eval", "create_train")] == ["J2", "J3"]
    assert state["observations"]["observe_job"]["J2"]["metrics"]["accuracy"] == .75
    assert count(app, Job) == 3 and count(app, JobSubmission) == 2 and count(app, DataOperation) == 0
