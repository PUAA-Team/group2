"""Stage 57-3：一键克隆作业——任意状态、任意类型按原参数复制为新草稿。"""
from conftest import create_user, login
from fastapi.testclient import TestClient

from model_platform.job_models import Job
from model_platform.models import DatasetVersion, ModelAsset, ModelVersion
from test_jobs import prepare
from test_stage57_1_job_compare import fixtures


def test_clone_copies_all_inputs_as_draft(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    created = admin.post(base + "/jobs", json={**payload, "name": "待克隆作业", "config": {"epochs": 7, "seed": 11}}).json()["data"]
    result = admin.post(base + f"/jobs/{created['id']}/clone")
    assert result.status_code == 201, result.text
    clone = result.json()["data"]
    assert clone["id"] != created["id"] and clone["status"] == "draft"
    assert clone["name"] == "待克隆作业 · 副本"
    # 全部 JobInput 字段原样复制（类型/模型/数据/设备/节点/优先级/配置），
    # 新草稿不带旧快照、结果与执行记录。
    for key in ("kind", "project_id", "model_version_id", "dataset_version_id",
                "device_kind", "min_memory_mb", "node_id", "priority"):
        assert clone[key] == created[key], key
    assert clone["config"] == {**created["config"], "epochs": 7, "seed": 11}
    assert clone["snapshot"] == {} and clone["result"] == {} and clone["execution"] is None


def test_clone_works_for_any_status_and_kind(app, admin, workspace):
    base, jobs, evaluate_id = fixtures(app, admin, workspace)
    # 评估作业克隆要过 inputs() 校验：模型版本须为已导入的可用版本
    # （57-1 夹具直写的预置模型版本不满足，测试里先置为可用态）。
    with app.state.sessions() as db:
        model_version = db.get(ModelVersion, db.get(Job, evaluate_id).model_version_id)
        model_version.status = "available"; model_version.source_ref = "upload://test-model"
        db.commit()
    # 已完成训练作业、进行中作业、评估作业均可克隆（重跑只接受已结束作业）。
    for job_id, name in ((jobs[0], "训练对比0 · 副本"), (jobs[1], "训练对比1 · 副本"), (evaluate_id, "评估对比 · 副本")):
        result = admin.post(base + f"/jobs/{job_id}/clone")
        assert result.status_code == 201, result.text
        assert result.json()["data"]["status"] == "draft"
        assert result.json()["data"]["name"] == name
    with app.state.sessions() as db:
        job = db.get(Job, jobs[1]); job.status = "running"; db.commit()
    result = admin.post(base + f"/jobs/{jobs[1]}/clone")
    assert result.status_code == 201, result.text
    assert result.json()["data"]["name"] == "训练对比1 · 副本"


def test_clone_long_name_truncated_to_100_chars(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    created = admin.post(base + "/jobs", json={**payload, "name": "克" * 100}).json()["data"]
    clone = admin.post(base + f"/jobs/{created['id']}/clone").json()["data"]
    assert clone["name"] == "克" * 95 + " · 副本" and len(clone["name"]) == 100


def test_clone_rejects_archived_model_and_dataset(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    created = admin.post(base + "/jobs", json=payload).json()["data"]
    with app.state.sessions() as db:
        model_version = db.get(ModelVersion, payload["model_version_id"])
        db.get(ModelAsset, model_version.model_id).archived = True
        db.commit()
    result = admin.post(base + f"/jobs/{created['id']}/clone")
    assert result.status_code == 409, result.text
    assert result.json()["error"]["code"] == "ASSET_ARCHIVED"
    with app.state.sessions() as db:
        model_version = db.get(ModelVersion, payload["model_version_id"])
        db.get(ModelAsset, model_version.model_id).archived = False
        db.get(DatasetVersion, payload["dataset_version_id"]).status = "processing"
        db.commit()
    result = admin.post(base + f"/jobs/{created['id']}/clone")
    assert result.status_code == 422, result.text
    assert result.json()["error"]["code"] == "INVALID_DATASET"


def test_clone_idempotency_key_returns_same_draft(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    created = admin.post(base + "/jobs", json=payload).json()["data"]
    headers = {"Idempotency-Key": "clone-1"}
    first = admin.post(base + f"/jobs/{created['id']}/clone", headers=headers)
    second = admin.post(base + f"/jobs/{created['id']}/clone", headers=headers)
    assert first.status_code == 201 and second.status_code == 201
    assert first.json()["data"]["id"] == second.json()["data"]["id"]
    third = admin.post(base + f"/jobs/{created['id']}/clone", headers={"Idempotency-Key": "clone-2"})
    assert third.json()["data"]["id"] != first.json()["data"]["id"]


def test_clone_rejects_unknown_cross_workspace_and_viewer(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    created = admin.post(base + "/jobs", json=payload).json()["data"]
    assert admin.post(base + "/jobs/job-missing/clone").status_code == 404
    other = admin.post("/api/v1/workspaces", json={"name": "另一空间"}).json()["data"]["id"]
    assert admin.post(f"/api/v1/workspaces/{other}/jobs/{created['id']}/clone").status_code == 404
    create_user(admin)
    with TestClient(app) as member:
        login(member, "member")
        member_id = member.get("/api/v1/auth/session").json()["data"]["user"]["id"]
        admin.post(base + "/members", json={"user_id": member_id, "role": "viewer"})
        assert member.post(base + f"/jobs/{created['id']}/clone").status_code == 403
