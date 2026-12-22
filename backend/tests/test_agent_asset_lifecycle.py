"""Typed asset and membership tools through isolated real backend APIs."""
from base64 import b64decode
from dataclasses import replace
import json

from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import create_user, login
from model_platform.administration_models import WorkspaceJoinRequest
from model_platform.data_models import AnnotationBatch
from model_platform.job_models import Job, ServiceCall
from model_platform.models import Dataset, DatasetVersion, Membership, ModelAsset, ModelVersion
from model_platform.services import workflow_hf
from test_adaptive_agent import advance, pending
from test_agent_conversation import deliver, mocked_model, new_chat
from test_agent_workflows import FILE, setup
from test_device_purposes import data
from test_direct_agent_tools import approve_once, count
from test_unified_agent import configure


def play(app, admin, url, n, *, before=None):
    approvals = []
    for _ in range(n):
        deliver(app, admin, url)
        state = advance(app, admin, url)
        if state["status"] == "tool_approval":
            tool = state["pending"]["tool"]
            if before:
                before(tool, state)
            approvals.append(tool)
            approve_once(admin, url, state, tool)
            state = advance(app, admin, url)
        if state["status"] in {"done", "failed", "cancelled"}:
            break
    return state, approvals


def test_approved_public_import_and_local_version_copy(app, admin, workspace, monkeypatch):
    base, _, _ = setup(app, admin, workspace)
    target = configure(admin, base)
    download_log = []
    before = count(app, Dataset)
    toolcall = {"tool": "import_public_dataset", "repo_id": "fixture/public", "file_path": "dataset/training.csv",
                "revision": "b" * 40, "name": "公开来源临时夹具", "task_type": "text_classification"}
    plan = [toolcall, {"tool": "copy_uploaded_dataset", "dataset": "D1", "name": "复制到当前空间的新资产"},
            {"tool": "finish", "note": "导入和复制已完成。"}]

    def fetch(settings, payload, cap):
        assert payload.repo_id == "fixture/public" and payload.revision == "b" * 40
        assert cap <= 10 * 1024 * 1024
        download_log.append(payload.model_dump())
        return FILE, {"commit": payload.revision, "repo_id": payload.repo_id, "file_path": payload.file_path}
    monkeypatch.setattr(workflow_hf, "fetch_public", fetch)
    calls = mocked_model(monkeypatch, lambda n, ctx: plan[n - 1])
    url = new_chat(admin, base, target, goal="从公开来源导入后复制", allow_experiment=True)

    def preview(tool, state):
        review = state["pending"]["summary"]
        if tool == "import_public_dataset":
            assert not download_log and count(app, Dataset) == before
            assert review["公开读取"].startswith("https://huggingface.co/datasets/fixture/public/")
        else:
            assert len(download_log) == 1 and count(app, Dataset) == before + 1
            assert "不读电脑" in review["效果"]
    state, approvals = play(app, admin, url, len(plan), before=preview)
    assert state["status"] == "done", state
    assert approvals == ["import_public_dataset", "copy_uploaded_dataset"]
    assert count(app, Dataset) == before + 2 and len(download_log) == 1
    assert set(state["observations"]["copy_uploaded_dataset"]) == {"ref", "status", "task_type", "version", "partition", "samples"}
    assert all(value not in json.dumps(calls, ensure_ascii=False) for value in ("fixture/public", "公开来源临时夹具", "复制到当前空间的新资产"))


def test_cancel_after_approved_fetch_drops_bytes_and_never_imports(app, admin, workspace, monkeypatch):
    base, _, _ = setup(app, admin, workspace)
    target = configure(admin, base)
    before = count(app, Dataset)
    mocked_model(monkeypatch, lambda *_: {"tool": "import_public_dataset", "repo_id": "fixture/public",
        "file_path": "train.csv", "revision": "b" * 40, "name": "不得导入", "task_type": "text_classification"})
    url = new_chat(admin, base, target, goal="导入指定公开文件")

    def fetch(_settings, payload, _cap):
        state = data(admin.get(url))
        assert state["status"] == "fetching_hf"
        data(admin.post(url + "/cancel", json={"revision": state["revision"]}))
        return FILE, {"commit": payload.revision}
    monkeypatch.setattr(workflow_hf, "fetch_public", fetch)
    deliver(app, admin, url)
    state = pending(app, admin, url, "tool_approval")
    approve_once(admin, url, state, "import_public_dataset")
    assert advance(app, admin, url)["status"] == "cancelled"
    assert count(app, Dataset) == before


def test_annotations_use_separate_approvals_and_publish_a_version_without_sample_egress(app, admin, workspace, monkeypatch):
    base, _, _ = setup(app, admin, workspace)
    target = configure(admin, base)
    plan = [
        {"tool": "find_annotation_sources", "query": "流程测试语料", "version": 1},
        {"tool": "create_annotation", "dataset": "D1", "name": "本地标注批次", "labels": ["label-private-a", "label-private-b"], "limit": 1},
        {"tool": "find_annotation_batches", "query": "本地标注批次"},
        {"tool": "label_sample", "batch": "A1", "index": 0, "value": "label-private-b", "submit": True},
        {"tool": "review_annotation", "batch": "A1", "indices": [0], "decision": "approved"},
        {"tool": "publish_annotation", "batch": "A1"},
        {"tool": "finish", "note": "标注批次已发布。"},
    ]
    calls = mocked_model(monkeypatch, lambda n, ctx: plan[n - 1])
    url = new_chat(admin, base, target, goal="按给定下标保存人工指定标注")
    state, approvals = play(app, admin, url, len(plan))
    assert state["status"] == "done", state
    assert approvals == ["create_annotation", "label_sample", "review_annotation", "publish_annotation"]
    assert state["observations"]["publish_annotation"]["ref"] == "D2"
    with app.state.sessions() as db:
        annotation = db.scalar(select(AnnotationBatch))
        assert annotation.status == "published" and annotation.output_version_id is not None
        version = db.get(DatasetVersion, annotation.output_version_id)
        assert version.provenance["operation"] == "annotation"
    assert all(needle not in json.dumps(calls, ensure_ascii=False)
               for needle in ("label-private-a", "label-private-b", "fixture a sample", "本地标注批次"))


def test_approved_image_prediction_uses_existing_workspace_dataset_not_provider(app, admin, workspace, monkeypatch):
    base, _, _ = setup(app, admin, workspace)
    # Serve a normal local image-classification service record; Worker prediction is out of scope here.
    app.state.settings = replace(app.state.settings, max_upload_bytes=1024 * 1024)
    data(admin.post(base + "/presets", json={"task_types": ["image_classification"]}))
    owner = data(admin.get("/api/v1/auth/session"))["user"]["id"]
    with app.state.sessions() as db:
        model = db.scalar(select(ModelVersion).join(ModelAsset).where(ModelAsset.task_type == "image_classification"))
        source = db.scalar(select(DatasetVersion).join(Dataset).where(Dataset.task_type == "image_classification"))
        asset = db.get(Dataset, source.dataset_id)
        name = asset.name
        job = Job(id="job_image_fixture", workspace_id=workspace, name="图像服务夹具", created_by=owner,
                  kind="service", model_version_id=model.id, status="ready",
                  snapshot={"task_type": "image_classification"})
        db.add(job)
        db.commit()
    target = configure(admin, base)
    data(admin.post(base + "/agent-authorizations", json={"tool": "planner_services", "mode": "always"}))
    plan = [
        {"tool": "lookup_data", "query": name, "version": 1, "task_type": "image_classification"},
        {"tool": "lookup_services", "query": "图像服务夹具"},
        {"tool": "invoke_image", "job": "R1", "dataset": "D1", "index": 1},
        {"tool": "finish", "note": "已提交内部图像预测。"},
    ]
    calls = mocked_model(monkeypatch, lambda n, ctx: plan[n - 1])
    url = new_chat(admin, base, target, goal="给本人图像服务提交一次内部预测样本")
    def before(tool, state):
        assert tool == "invoke_image" and state["pending"]["summary"]["样本下标"] == 1
        assert count(app, ServiceCall) == 0
    state, approvals = play(app, admin, url, len(plan), before=before)
    assert state["status"] == "done" and approvals == ["invoke_image"]
    assert state["observations"]["invoke_image"]["call"] == "C1"
    with app.state.sessions() as db:
        call = db.scalar(select(ServiceCall))
        blob = call.input["image_base64"]
        assert len(b64decode(blob, validate=True)) > 32
    assert blob not in json.dumps(calls) and "image_base64" not in json.dumps(calls)


def test_existing_platform_member_lifecycle_uses_exact_account_and_pending_invite(app, admin, workspace, monkeypatch):
    base, _, _ = setup(app, admin, workspace)
    target = configure(admin, base)
    data(admin.post(base + "/agent-authorizations", json={"tool": "planner_members", "mode": "always"}))
    member = create_user(admin, "localtarget")
    joining = create_user(admin, "localjoiner")
    invite = data(admin.post(base + "/invites", json={"role": "viewer", "require_approval": True, "max_uses": 1}), 201)
    with TestClient(app) as actor:
        login(actor, "localjoiner")
        data(actor.post("/api/v1/workspaces/join", json={"code": invite["code"]}))
    plan = [
        {"tool": "list_workspace_joins"},
        {"tool": "review_workspace_join", "account": "localjoiner", "decision": "approve"},
        {"tool": "add_workspace_member", "account": "localtarget", "role": "editor"},
        {"tool": "remove_workspace_member", "account": "localtarget"},
        {"tool": "finish", "note": "成员改动完成。"},
    ]
    calls = mocked_model(monkeypatch, lambda n, ctx: plan[n - 1])
    url = new_chat(admin, base, target, goal="测试当前空间的普通成员操作")
    def before(tool, state):
        assert state["pending"]["summary"]["账号"] == ("localjoiner" if tool == "review_workspace_join" else "localtarget")
        with app.state.sessions() as db:
            existing = db.get(Membership, (workspace, member["id"]))
            if tool == "add_workspace_member":
                assert not existing
            if tool == "remove_workspace_member":
                assert existing and existing.role == "editor"
    state, approvals = play(app, admin, url, len(plan), before=before)
    assert state["status"] == "done", state
    assert approvals == ["review_workspace_join", "add_workspace_member", "remove_workspace_member"]
    with app.state.sessions() as db:
        assert db.get(Membership, (workspace, joining["id"])).role == "viewer"
        assert not db.get(Membership, (workspace, member["id"]))
        assert db.scalar(select(WorkspaceJoinRequest)).status == "approved"
    assert all(needle not in json.dumps(calls, ensure_ascii=False) for needle in ("localtarget", "localjoiner", invite["code"]))


def test_successful_training_card_has_names_details_and_stable_private_aliases(app, admin, workspace, monkeypatch):
    from test_agent_conversation import send_message
    from test_unified_agent import cards
    base, _, values = setup(app, admin, workspace)
    owner = data(admin.get("/api/v1/auth/session"))["user"]["id"]
    other = create_user(admin, "hiddenjobowner")["id"]
    space2 = data(admin.post("/api/v1/workspaces", json={"name": "不可混入目录的空间"}), 201)["id"]
    target_names = [f"真实训练名称-{n}" for n in range(7)]
    actual = []
    for n, name in enumerate(target_names):
        created = data(admin.post(base + "/jobs", json={"name": name, "model_version_id": values["model_version_id"],
                            "dataset_version_id": values["dataset_version_id"]}), 201)
        actual.append(created["id"])
    with app.state.sessions() as db:
        for n, ident in enumerate(actual):
            row = db.get(Job, ident)
            row.status, row.device_kind = "succeeded", "cuda" if n == 2 else "cpu"
            row.snapshot, row.result = {"task_type": "text_classification"}, {
                "accuracy": .4372 if n == 6 else .6, "validation_samples": 900}
        for suffix, creator, ws in [("foreign", owner, space2), ("other", other, workspace), ("failed", owner, workspace),
                                     ("eval", owner, workspace), ("svc", owner, workspace)]:
            row = Job(id="job_" + suffix, created_by=creator, workspace_id=ws,
                      name=target_names[6] if suffix in {"foreign", "other"} else "额外类别-" + suffix,
                      model_version_id=values["model_version_id"], dataset_version_id=values["dataset_version_id"],
                      kind={"eval": "evaluate", "svc": "service"}.get(suffix, "train"),
                      status={"failed": "failed", "svc": "ready"}.get(suffix, "succeeded"), device_kind="cpu")
            db.add(row)
        db.commit()
    target = configure(admin, base)
    data(admin.post(base + "/agent-authorizations", json={"tool": "planner_services", "mode": "always"}))
    picked = {}
    def choose(n, ctx):
        obs = ctx["observations"]
        if n == 1:
            return {"tool": "find_jobs", "status": "succeeded"}
        if n == 2:
            page = obs["find_jobs"]
            assert page["total"] == 7 and page["next_page"] == 2 and len(page["items"]) == 5
            picked["ref"] = page["items"][0]["ref"]
            return {"tool": "find_jobs", "status": "succeeded", "page": 2}
        if n == 3:
            page = obs["find_jobs"]
            assert page["total"] == 7 and page["next_page"] is None and len(page["items"]) == 2
            assert ctx["prior_observations"][0]["receipt"]["page"] == 1
            return {"tool": "finish", "note": "全部名称和详情均在任务卡片。"}
        if n == 4:
            return {"tool": "lookup_jobs", "query": target_names[6], "kind": "train"}
        if n == 5:
            match = obs["lookup_jobs"]
            assert match["match"] == "exact" and match["items"][0]["ref"] == picked["ref"]
            return {"tool": "read_job_result", "job": picked["ref"]}
        if n == 6:
            assert obs["read_job_result"]["metrics"]["accuracy"] == .4372
            return {"tool": "find_jobs", "status": "succeeded", "kind": "evaluate"}
        if n == 7:
            assert obs["find_jobs"]["total"] == 1 and obs["find_jobs"]["items"][0]["kind"] == "evaluate"
            return {"tool": "list_services", "status": "ready"}
        assert obs["list_services"]["total"] == 1 and obs["list_services"]["items"][0]["kind"] == "service"
        return {"tool": "finish", "note": "已查到训练验证结果、评估以及服务。"}
    calls = mocked_model(monkeypatch, choose)
    url = new_chat(admin, base, target, goal="有哪些成功的")
    state, approvals = play(app, admin, url, 3)
    assert state["status"] == "done" and not approvals
    directory = cards(state, "jobs")
    assert [x["total"] for x in directory] == [7, 7]
    assert {row["title"] for card in directory for row in card["rows"]} == set(target_names)
    assert all(row["path"].startswith("/runs/job_") for card in directory for row in card["rows"])
    assert all(name not in json.dumps(calls, ensure_ascii=False) for name in target_names)
    assert not any(ident in json.dumps(calls) for ident in actual)
    data(send_message(admin, url, "查 " + target_names[6] + " 的最后验证结果，以及成功评估和上线服务"))
    state, _ = play(app, admin, url, 5)
    assert state["status"] == "done"
    assert cards(state, "results")[0]["rows"][0]["title"] == target_names[6]
    assert cards(state, "results")[0]["rows"][0]["metrics"]["accuracy"] == .4372
    state_records = cards(state, "jobs")
    assert state_records[-2]["rows"][0]["title"] == "额外类别-eval"
    assert state_records[-1]["rows"][0]["title"] == "额外类别-svc"
    assert all(ident not in json.dumps(calls) for ident in [*actual, "job_foreign", "job_other", "job_eval", "job_svc"])


def test_unspecified_data_training_is_created_and_submitted_by_tools_without_manual_draft(app, admin, workspace, monkeypatch):
    from model_platform.job_models import JobSubmission
    from test_direct_agent_tools import finish_worker
    from test_jobs import node_client
    base, _, _ = setup(app, admin, workspace)
    target = configure(admin, base)
    def choose(n, ctx):
        offered = {item["tool"] for item in ctx["tools"]}
        assert {"create_train", "submit_job", "observe_job"} <= offered
        obs = ctx["observations"]
        if n == 1:
            return {"tool": "find_data", "task_type": "text_classification"}
        if n == 2:
            return {"tool": "find_models", "task_type": "text_classification"}
        if n == 3:
            candidate = next(item for item in obs["find_data"]["items"] if item["partition"] == "unassigned")
            return {"tool": "create_train", "dataset": candidate["ref"], "model": obs["find_models"]["items"][0]["ref"], "epochs": 1}
        if n == 4:
            return {"tool": "submit_job", "job": obs["create_train"]["job"]}
        if n == 5:
            return {"tool": "observe_job", "job": obs["submit_job"]["job"]}
        assert obs["observe_job"]["J1"]["status"] == "succeeded"
        return {"tool": "finish", "note": "所选数据的训练已成功。"}
    mocked_model(monkeypatch, choose)
    url = new_chat(admin, base, target, goal="帮我完整完成一次训练任务，随便选一个数据集就行", allow_experiment=True)
    with node_client(app, admin, workspace) as worker:
        for _ in range(6):
            deliver(app, admin, url)
            state = advance(app, admin, url)
            if state["status"] == "tool_approval":
                assert count(app, JobSubmission) == 0
                tool = state["pending"]["tool"]
                assert tool in {"create_train", "submit_job"}
                assert count(app, Job) == (0 if tool == "create_train" else 1)
                approve_once(admin, url, state, tool)
                state = advance(app, admin, url)
                if tool == "submit_job":
                    assert count(app, JobSubmission) == 1
                    finish_worker(worker, training=True)
    assert state["status"] == "done" and count(app, Job) == 1
