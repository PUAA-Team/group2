"""Real control-plane API/controller/queue; external model and Worker results are fixtures."""
import json

from sqlalchemy import select

from model_platform.data_models import DataOperation
from model_platform.job_models import Job, JobSubmission, ServiceCall
from model_platform.models import ModelAsset, ModelVersion, User, Workspace
from test_adaptive_agent import advance, pending
from test_agent_conversation import deliver, mocked_model, new_chat, send_message
from test_agent_workflows import FILE, setup
from test_device_purposes import data
from test_direct_agent_tools import approve_once, count, finish_worker
from test_jobs import node_client
from test_unified_agent import cards, configure


DATASET_NAME = "多类情感分析-Sp1786-9000"


def test_followup_named_v2_train_eval_deploy_call_stop(app, admin, workspace, monkeypatch):
    base, _, original = setup(app, admin, workspace)
    archive = data(admin.post(base + "/dataset-imports",
        data={"name": DATASET_NAME, "task_type": "text_classification"},
        files={"file": ("train.csv", FILE, "text/csv")}), 201)["dataset"]
    chosen = data(admin.post(base + "/datasets/" + archive["id"] + "/versions",
                             files={"file": ("v2.csv", FILE + b"v2,a\n", "text/csv")}), 201)
    latest = data(admin.post(base + "/datasets/" + archive["id"] + "/versions",
                             files={"file": ("v3.csv", FILE + b"v3,b\n", "text/csv")}), 201)
    assert (chosen["number"], latest["number"]) == (2, 3)
    with app.state.sessions() as db:
        model = db.get(ModelVersion, original["model_version_id"])
        model_name, model_version = db.get(ModelAsset, model.model_id).name, model.version
    target = configure(admin, base)
    out = "private-worker-prediction"
    inference_input = "isolated inference input"
    train_prompt = DATASET_NAME + " v2帮我完成一次训练，再评估并测试部署后的推理"

    def choose(n, ctx):
        obs = ctx["observations"]
        tools = {row["tool"] for row in ctx["tools"]}
        # The tool contract is not hidden just because D/M/J aliases have not yet been discovered.
        assert {"create_train", "submit_job", "create_eval", "create_service", "deploy_service",
                "observe_service", "invoke_service", "observe_call", "stop_run"} <= tools
        if n == 1:
            return {"tool": "list_datasets"}
        if n == 2:
            assert obs["list_datasets"]["total"] == 3
            return {"tool": "finish", "note": "目录见上方卡片。"}
        if "lookup_data" not in obs:
            assert ctx["answer"] == train_prompt
            return {"tool": "lookup_data", "query": DATASET_NAME, "version": 2}
        data_row = obs["lookup_data"]["items"][0]
        assert obs["lookup_data"]["match"] == "exact" and data_row["version"] == 2
        assert "title" not in data_row and "path" not in data_row
        if "split_data" not in obs:
            return {"tool": "split_data", "dataset": data_row["ref"]}
        if "observe_data" not in obs:
            return {"tool": "observe_data", "preparation": obs["split_data"]["preparation"]}
        if "publish_data" not in obs:
            return {"tool": "publish_data", "preparation": obs["split_data"]["preparation"]}
        if "lookup_models" not in obs:
            return {"tool": "lookup_models", "query": model_name, "version": model_version}
        model_row = obs["lookup_models"]["items"][0]
        assert obs["lookup_models"]["match"] == "exact"
        assert "title" not in model_row and "version" not in model_row and "path" not in model_row
        splits = {row["partition"]: row["ref"] for row in obs["publish_data"]["items"]}
        if "create_train" not in obs:
            return {"tool": "create_train", "dataset": splits["train"], "model": model_row["ref"], "epochs": 1}
        if "J1" not in obs.get("observe_job", {}):
            return {"tool": "observe_job" if "submit_job" in obs else "submit_job", "job": "J1"}
        if "create_eval" not in obs:
            return {"tool": "create_eval", "training": "J1", "dataset": splits["test"]}
        if "J2" not in obs["observe_job"]:
            return {"tool": "observe_job" if obs["submit_job"]["job"] == "J2" else "submit_job", "job": "J2"}
        assert obs["observe_job"]["J2"]["metrics"]["accuracy"] == .75
        if "create_service" not in obs:
            return {"tool": "create_service", "model": obs["observe_job"]["J1"]["artifact_model"], "name": "隔离推理服务"}
        if "deploy_service" not in obs:
            return {"tool": "deploy_service", "job": "J3"}
        if "observe_service" not in obs:
            return {"tool": "observe_service", "job": "J3"}
        assert obs["observe_service"]["status"] == "ready"
        if "invoke_service" not in obs:
            return {"tool": "invoke_service", "job": "J3", "text": inference_input}
        if "observe_call" not in obs:
            return {"tool": "observe_call", "call": obs["invoke_service"]["call"]}
        assert obs["observe_call"]["status"] == "succeeded"
        if "stop_run" not in obs:
            return {"tool": "stop_run", "job": "J3"}
        return {"tool": "finish", "note": "已查看训练、评估和推理回执。"}

    calls = mocked_model(monkeypatch, choose)
    url = new_chat(admin, base, target, goal="有哪些可用数据集？", allow_experiment=True)
    deliver(app, admin, url)
    deliver(app, admin, url)
    listed = pending(app, admin, url, "done")
    catalog = cards(listed, "dataset_assets")[0]
    assert any(row["title"] == DATASET_NAME and row["versions"] == 3 for row in catalog["rows"])
    data(send_message(admin, url, train_prompt))
    from model_platform.operations_runner import run_one
    with node_client(app, admin, workspace) as worker:
        for _ in range(28):
            deliver(app, admin, url)
            state = advance(app, admin, url)
            if state["status"] == "tool_approval":
                tool = state["pending"]["tool"]
                before_jobs, before_submitted, before_calls = (count(app, cls) for cls in (Job, JobSubmission, ServiceCall))
                if tool == "split_data":
                    assert state["pending"]["summary"]["数据"]["版本"] == 2
                    assert state["pending"]["summary"]["数据"]["版本 ID"] == chosen["id"]
                    assert count(app, DataOperation) == 0
                if tool.startswith("create_"):
                    assert before_submitted == before_jobs
                approve_once(admin, url, state, tool)
                state = advance(app, admin, url)
                if tool == "split_data":
                    assert run_one(app.state.sessions, app.state.settings)
                if tool.startswith("create_"):
                    assert count(app, Job) == before_jobs + 1
                    assert count(app, JobSubmission) == before_submitted
                if tool == "submit_job":
                    assert count(app, JobSubmission) == before_submitted + 1
                    finish_worker(worker, training=state["observations"]["submit_job"]["kind"] == "train")
                if tool == "deploy_service":
                    assert count(app, JobSubmission) == before_submitted + 1
                    assignment = data(worker.post("/api/worker/v1/claim", json={}))
                    route = "/api/worker/v1/executions/" + assignment["execution_id"]
                    data(worker.post(route + "/events", json={"seq": 1, "type": "ready", "payload": {}}))
                if tool == "invoke_service":
                    assert count(app, ServiceCall) == before_calls + 1
                    with app.state.sessions() as db:
                        call = db.scalar(select(ServiceCall))
                        assert call.input["text"] == inference_input
                        call_id = call.id
                    data(worker.post(route + "/calls/" + call_id, json={"status": "succeeded", "result": {"text": out}}))
            if state["status"] == "done":
                break
    assert state["status"] == "done", state
    assert count(app, Job) == count(app, JobSubmission) == 3 and count(app, ServiceCall) == 1
    assert state["observations"]["stop_run"]["status"] == "stopping"
    assert any(row["detail"] == out for card in cards(state, "platform") for row in card["rows"])
    outbound = json.dumps(calls, ensure_ascii=False)
    assert out not in outbound and inference_input not in outbound
    assert chosen["id"] not in outbound and model_name not in outbound
    assert not any("需要补充条件" == item["label"] for item in state["trace"])


def test_profile_and_workspace_changes_approval_and_stale_binding(app, admin, workspace, monkeypatch):
    base, _, _ = setup(app, admin, workspace)
    target = configure(admin, base)
    with app.state.sessions() as db:
        owner = db.get(User, db.get(Workspace, workspace).owner_id)
        original_display, original_space = owner.display_name, db.get(Workspace, workspace).name
    for topic in ("profile", "workspaces"):
        data(admin.post(base + "/agent-authorizations", json={"tool": topic, "mode": "always"}))
    canned = [
        {"tool": "platform_info", "topic": "profile"},
        {"tool": "platform_info", "topic": "workspaces"},
        {"tool": "update_profile", "display_name": "甲示例"},
        {"tool": "rename_workspace", "name": "乙当前空间"},
        {"tool": "create_workspace", "name": "丙新空间"},
        {"tool": "finish", "note": "已更新资料和工作空间。"},
    ]
    calls = mocked_model(monkeypatch, lambda n, ctx: canned[n - 1])
    url = new_chat(admin, base, target, goal="查看我的资料和空间，并批准后更新", allow_experiment=False)
    before = count(app, Workspace)
    for _ in canned:
        deliver(app, admin, url)
        state = advance(app, admin, url)
        if state["status"] == "tool_approval":
            tool = state["pending"]["tool"]
            with app.state.sessions() as db:
                current = db.get(Workspace, workspace)
                if tool == "update_profile":
                    assert db.get(User, current.owner_id).display_name == original_display
                if tool == "rename_workspace":
                    assert current.name == original_space
                if tool == "create_workspace":
                    assert count(app, Workspace) == before
            approve_once(admin, url, state, tool)
            state = advance(app, admin, url)
    assert state["status"] == "done"
    assert all(value not in json.dumps(calls, ensure_ascii=False) for value in ("甲示例", "乙当前空间", "丙新空间"))
    with app.state.sessions() as db:
        assert db.get(Workspace, workspace).name == "乙当前空间"
        assert db.get(User, db.get(Workspace, workspace).owner_id).display_name == "甲示例"
        assert db.scalar(select(Workspace).where(Workspace.name == "丙新空间")).owner_id == db.get(Workspace, workspace).owner_id
    assert count(app, Workspace) == before + 1

    mocked_model(monkeypatch, lambda *_: {"tool": "rename_workspace", "name": "不应写入"})
    url = new_chat(admin, base, target, goal="改名")
    deliver(app, admin, url)
    state = pending(app, admin, url, "tool_approval")
    approve_once(admin, url, state, "rename_workspace")
    with app.state.sessions() as db:
        item = db.get(Workspace, workspace)
        item.name, item.revision = "并发手动改名", item.revision + 1
        db.commit()
    assert pending(app, admin, url, "failed")["pending"]["error"] == "AGENT_STALE_APPROVAL"
    with app.state.sessions() as db:
        assert db.get(Workspace, workspace).name == "并发手动改名"


def test_lookup_never_selects_archived_unavailable_or_other_workspace_versions(app, admin, workspace, monkeypatch):
    from model_platform.models import Dataset, DatasetVersion
    base, _, original = setup(app, admin, workspace)
    other = "/api/v1/workspaces/" + data(admin.post("/api/v1/workspaces", json={"name": "独立空间"}), 201)["id"]

    def add(path, name):
        return data(admin.post(path + "/dataset-imports",
            data={"name": name, "task_type": "text_classification"},
            files={"file": ("asset.csv", FILE, "text/csv")}), 201)

    hidden = add(other, "仅另一空间")
    archived = add(base, "归档材料")
    unready = add(base, "未就绪材料")
    with app.state.sessions() as db:
        db.get(Dataset, archived["dataset"]["id"]).archived = True
        db.get(DatasetVersion, unready["version"]["id"]).status = "pending"
        local_id = db.get(DatasetVersion, original["dataset_version_id"]).id
        db.commit()

    queries = [("仅另一空间", None, "none"), ("归档材料", None, "none"), ("未就绪材料", None, "none"),
               (hidden["version"]["id"], None, "none"), ("流程测试语料", 9999, "none"),
               ("流程测试", None, "candidate"), (local_id, 1, "exact")]
    target = configure(admin, base)

    def choose(n, ctx):
        if n > 1:
            assert ctx["observations"]["lookup_data"]["match"] == queries[n - 2][2]
            assert all("query" not in item["arguments"] for item in ctx.get("prior_observations", []))
        if n <= len(queries):
            query, version, _ = queries[n - 1]
            return {"tool": "lookup_data", "query": query, "version": version}
        return {"tool": "finish", "note": "隔离目录核对完成。"}
    calls = mocked_model(monkeypatch, choose)
    url = new_chat(admin, base, target, goal="核对指定任务的可用数据版本")
    for _ in range(len(queries) + 1):
        deliver(app, admin, url)
    state = pending(app, admin, url, "done")
    assert all(row["path"].endswith(db_id) is False for card in cards(state, "datasets") for row in card["rows"]
               for db_id in [hidden["dataset"]["id"], archived["dataset"]["id"], unready["dataset"]["id"]])
    assert all(value not in json.dumps(calls, ensure_ascii=False)
               for value in (local_id, hidden["version"]["id"], "归档材料", "未就绪材料"))


def test_platform_operations_do_not_expand_business_rights_or_read_only_sessions(app, admin, workspace, monkeypatch):
    from fastapi.testclient import TestClient
    from conftest import create_user, login
    from test_assistants import connection, authorize

    base, _, _ = setup(app, admin, workspace)
    target = connection(admin)
    authorize(admin, base, target, scopes=["agent"], daily_requests=100)
    user = create_user(admin, "scopededitor", deny_actions=["services.write", "services.invoke", "workspaces.create"],
                       allow_actions=["assistants.use", "models.read", "training.read", "services.read"])
    data(admin.post(base + "/members", json={"user_id": user["id"], "role": "editor"}))

    def choose(_, ctx):
        tools = {item["tool"] for item in ctx["tools"]}
        assert {"create_service", "deploy_service", "invoke_service", "rename_workspace", "create_workspace",
                "create_train", "submit_job"}.isdisjoint(tools)
        assert {"lookup_services", "update_profile"} <= tools
        return {"tool": "finish", "note": "仅有权限允许的操作。"}
    mocked_model(monkeypatch, choose)
    with TestClient(app) as actor:
        login(actor, "scopededitor")
        url = new_chat(actor, base, target)
        deliver(app, actor, url)
        assert pending(app, actor, url, "done")["status"] == "done"

    def readonly(_, ctx):
        tools = {item["tool"] for item in ctx["tools"]}
        assert {"create_service", "deploy_service", "invoke_service", "rename_workspace", "create_workspace",
                "update_profile", "stop_run", "create_train", "submit_job"}.isdisjoint(tools)
        assert {"lookup_services", "lookup_data"} <= tools
        return {"tool": "finish", "note": "没有执行写操作。"}
    mocked_model(monkeypatch, readonly)
    url = new_chat(admin, base, target, goal="只查询，不要修改或提交任务。", allow_experiment=True)
    deliver(app, admin, url)
    assert pending(app, admin, url, "done")["status"] == "done"


def test_regular_data_ops_run_and_publish_without_relabeling_partitions(app, admin, workspace, monkeypatch):
    from model_platform.operations_runner import run_one
    from model_platform.models import DatasetVersion
    base, _, original = setup(app, admin, workspace)
    target = configure(admin, base)
    plan = [
        {"tool": "lookup_data", "query": "流程测试语料", "version": 1},
        {"tool": "clean_data", "dataset": "D1"},
        {"tool": "observe_data", "preparation": "P1"},
        {"tool": "publish_data", "preparation": "P1"},
        {"tool": "augment_data", "dataset": "D2", "methods": ["punctuation"]},
        {"tool": "observe_data", "preparation": "P2"},
        {"tool": "publish_data", "preparation": "P2"},
        {"tool": "finish", "note": "已处理数据。"},
    ]
    mocked_model(monkeypatch, lambda n, _: plan[n - 1])
    url = new_chat(admin, base, target, goal="清洗数据再做标点增强", allow_experiment=True)
    for _ in plan:
        deliver(app, admin, url)
        state = advance(app, admin, url)
        if state["status"] == "tool_approval":
            name = state["pending"]["tool"]
            approve_once(admin, url, state, name)
            state = advance(app, admin, url)
            if name in {"clean_data", "augment_data"}:
                assert run_one(app.state.sessions, app.state.settings)
                assert state["observations"][name]["status"] == "queued"
    assert state["status"] == "done", state
    assert state["observations"]["publish_data"]["items"][0]["partition"] == "unassigned"
    with app.state.sessions() as db:
        processed = db.scalars(select(DatasetVersion).where(DatasetVersion.parent_version_id.is_not(None))).all()
        assert {v.provenance["operation"] for v in processed} == {"clean", "augment"}
        assert next(v for v in processed if v.provenance["operation"] == "clean").parent_version_id == original["dataset_version_id"]


def test_existing_draft_repeat_and_member_role_use_own_scope_and_single_approvals(app, admin, workspace, monkeypatch):
    from conftest import create_user
    from model_platform.models import Membership
    base, _, original = setup(app, admin, workspace)
    target = configure(admin, base)
    member = create_user(admin, "localordinary")
    data(admin.post(base + "/members", json={"user_id": member["id"], "role": "viewer"}))
    original_job = data(admin.post(base + "/jobs", json={"name": "现有训练草稿",
                        "dataset_version_id": original["dataset_version_id"], "model_version_id": original["model_version_id"]}), 201)
    plan = [
        {"tool": "list_training_runs", "status": "draft"},
        {"tool": "submit_draft", "job": "R1"},
        {"tool": "stop_run", "job": "R1"},
        {"tool": "retry_run", "job": "R1"},
        {"tool": "list_training_runs", "status": "draft"},
        {"tool": "retry_run", "job": "R1"},
        {"tool": "change_member_role", "account": "localordinary", "role": "editor"},
        {"tool": "finish", "note": "已停止、建立重跑草稿并更新角色。"},
    ]
    calls = mocked_model(monkeypatch, lambda n, _: plan[n - 1])
    url = new_chat(admin, base, target, goal="测试本人任务管理和普通成员角色更新", allow_experiment=True)
    approved = []
    for _ in plan:
        deliver(app, admin, url)
        state = advance(app, admin, url)
        if state["status"] == "tool_approval":
            name = state["pending"]["tool"]
            approved.append(name)
            if name == "change_member_role":
                assert state["pending"]["summary"]["原角色"] == "viewer"
                with app.state.sessions() as db:
                    assert db.get(Membership, (workspace, member["id"])).role == "viewer"
            approve_once(admin, url, state, name)
            state = advance(app, admin, url)
    assert state["status"] == "done", state
    assert approved == ["submit_draft", "stop_run", "retry_run", "change_member_role"]
    assert state["observations"]["retry_run"]["reused"]
    assert count(app, JobSubmission) == 1 and count(app, Job) == 2
    with app.state.sessions() as db:
        assert db.get(Job, original_job["id"]).status == "cancelled"
        assert db.scalar(select(Job).where(Job.id != original_job["id"])).status == "draft"
        assert db.get(Membership, (workspace, member["id"])).role == "editor"
    assert "localordinary" not in json.dumps(calls, ensure_ascii=False)

    # A space owner cannot use this tool to change their own role.
    mocked_model(monkeypatch, lambda *_: {"tool": "change_member_role", "account": "owner", "role": "viewer"})
    url = new_chat(admin, base, target, goal="更改我的角色")
    deliver(app, admin, url)
    assert pending(app, admin, url, "failed")["pending"]["error"] == "AGENT_MEMBER_PROTECTED"


def test_agent_honors_selected_cuda_card_and_training_configuration(app, admin, workspace, monkeypatch):
    from model_platform.compute_models import ComputeDevice
    base, _, original = setup(app, admin, workspace)
    target = configure(admin, base)
    selection = {}
    def choose(n, ctx):
        if n == 1:
            return {"tool": "find_resources", "device": "cuda"}
        if n == 2:
            ref = ctx["observations"]["find_resources"]["devices"][0]
            assert ref["available"] and ref["memory_mb"] == 8000
            selection["gpu"] = ref["ref"]
            return {"tool": "lookup_data", "query": "流程测试语料", "version": 1}
        if n == 3:
            return {"tool": "find_models", "task_type": "text_classification"}
        if n == 4:
            return {"tool": "create_train", "dataset": "D1", "model": "M1", "device": "cuda", "gpu": selection["gpu"],
                    "name": "隔离固定显卡训练", "epochs": 21, "learning_rate": .02, "validation_ratio": .25,
                    "preemptible": True, "min_memory_mb": 1024}
        if n == 5:
            return {"tool": "submit_job", "job": "J1"}
        return {"tool": "finish", "note": "训练已进入队列。"}
    calls = mocked_model(monkeypatch, choose)
    url = new_chat(admin, base, target, goal="在授权设备上运行隔离训练", allow_experiment=True)
    with node_client(app, admin, workspace) as worker:
        with app.state.sessions() as db:
            gpu = db.scalar(select(ComputeDevice).where(ComputeDevice.kind == "cuda"))
            gpu_id, assigned_node, hardware_id = gpu.id, gpu.node_id, gpu.hardware_id
        for _ in range(6):
            deliver(app, admin, url)
            state = advance(app, admin, url)
            if state["status"] == "tool_approval":
                assert state["pending"]["summary"]["固定显卡 ID"] == gpu_id
                approve_once(admin, url, state, state["pending"]["tool"])
                state = advance(app, admin, url)
        assert state["status"] == "done"
        lease = data(worker.post("/api/worker/v1/claim", json={}))
        assert lease["device"]["hardware_id"] == hardware_id
    with app.state.sessions() as db:
        row = db.scalar(select(Job))
        assert (row.name, row.device_id, row.node_id, row.min_memory_mb) == ("隔离固定显卡训练", gpu_id, assigned_node, 1024)
        assert row.config["epochs"] == 21 and row.config["learning_rate"] == .02 and row.config["preemptible"]
    assert "RTX test" not in json.dumps(calls) and gpu_id not in json.dumps(calls)


def test_missing_reference_is_no_side_effect_and_agent_can_recover(app, admin, workspace, monkeypatch):
    base, _, _ = setup(app, admin, workspace)
    target = configure(admin, base)
    def choose(n, ctx):
        if n == 1:
            return {"tool": "create_train", "dataset": "D1", "model": "M1"}
        if n == 2:
            receipt = ctx["observations"]["create_train"]
            assert receipt["status"] == "missing_reference" and receipt["missing"] == {"dataset": "D1", "model": "M1"}
            return {"tool": "lookup_data", "query": "流程测试语料"}
        if n == 3:
            return {"tool": "find_models", "task_type": "text_classification"}
        return {"tool": "create_train", "dataset": ctx["observations"]["lookup_data"]["items"][0]["ref"],
                "model": ctx["observations"]["find_models"]["items"][0]["ref"]}
    mocked_model(monkeypatch, choose)
    url = new_chat(admin, base, target, goal="准备训练任务", allow_experiment=True)
    deliver(app, admin, url)
    assert advance(app, admin, url)["status"] == "planning" and count(app, Job) == 0
    for _ in range(3):
        deliver(app, admin, url)
    state = pending(app, admin, url, "tool_approval")
    assert state["pending"]["tool"] == "create_train" and count(app, Job) == 0
