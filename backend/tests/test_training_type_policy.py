from dataclasses import replace
from fastapi.testclient import TestClient

from conftest import create_group, create_user, login
from test_device_purposes import claim, data
from test_jobs import node_client, prepare, submit

PREFIX = "training.type."
TEXT = PREFIX + "text_classification.write"
IMAGE = PREFIX + "image_classification.write"
SEGMENTATION = PREFIX + "image_segmentation.write"
QWEN = PREFIX + "llm_sft.write"


def edit(client, path, item, **changes):
    return data(client.patch(path, headers={"If-Match": str(item["revision"])}, json=changes))


def test_group_allowlist_intersects_user_allowlist_and_denies_override(app, admin, workspace):
    base, text = prepare(app, admin, workspace)
    app.state.settings = replace(app.state.settings, max_upload_bytes=1024 * 1024)
    data(admin.post(base + "/presets", json={"task_types": ["image_classification", "llm_sft"]}))
    options = data(admin.get(base + "/job-options"))
    by_type = {row["task_type"]: row for row in options["models"]}
    versions = {row["task_type"]: row for row in options["datasets"]}
    group = create_group(admin, name="教学权限",
        allow_actions=["training.write", "training.read", "models.read", "datasets.read", TEXT, QWEN])
    member = create_user(admin, group_id=group["id"], allow_actions=[TEXT, IMAGE])
    data(admin.post(base + "/members", json={"user_id": member["id"], "role": "editor"}))
    with TestClient(app) as client:
        login(client, "member")
        assert data(client.get(base + "/job-options"))["allowed_training_types"] == ["text_classification"]
        text_job = data(client.post(base + "/jobs", json=text), 201)
        for task in ("image_classification", "llm_sft"):
            payload = {**text, "model_version_id": by_type[task]["id"], "dataset_version_id": versions[task]["id"],
                       "device_kind": "cuda" if task == "llm_sft" else "cpu"}
            created = client.post(base + "/jobs", json=payload)
            assert created.status_code == 403 and created.json()["error"]["code"] == "TRAINING_TYPE_FORBIDDEN"
            assert client.patch(base + "/jobs/" + text_job["id"], json=payload,
                headers={"If-Match": str(text_job["revision"])}).status_code == 403
        member = edit(admin, "/api/v1/admin/users/" + member["id"], member, deny_actions=[TEXT])
        assert data(client.get(base + "/job-options"))["allowed_training_types"] == []
        blocked = client.post(base + f"/jobs/{text_job['id']}/submit", headers={"If-Match": str(text_job["revision"])})
        assert blocked.status_code == 403 and blocked.json()["error"]["code"] == "TRAINING_TYPE_FORBIDDEN"
        # Read and stop remain permitted even after training type withdrawal.
        assert data(client.get(base + f"/jobs/{text_job['id']}"))["status"] == "draft"
        assert data(client.post(base + f"/jobs/{text_job['id']}/stop"))["status"] == "cancelled"
        assert client.post(base + f"/jobs/{text_job['id']}/retry").status_code == 403


def test_revoke_queued_training_type_then_restore(app, admin, workspace):
    base, text = prepare(app, admin, workspace)
    group = create_group(admin, name="原有策略", allow_actions=[
        "training.write", "training.read", "models.read", "datasets.read"])
    member = create_user(admin, group_id=group["id"])
    data(admin.post(base + "/members", json={"user_id": member["id"], "role": "editor"}))
    with TestClient(app) as client, node_client(app, admin, workspace) as worker:
        login(client, "member")
        assert data(client.get(base + "/job-options"))["allowed_training_types"] == [
            "text_classification", "image_classification", "image_segmentation", "llm_sft"]
        queued = submit(client, base, text)
        group = edit(admin, "/api/v1/admin/groups/" + group["id"], group, deny_actions=[TEXT])
        assert claim(worker) is None
        view = data(client.get(base + f"/jobs/{queued['id']}"))
        assert view["status"] == "queued" and view["queue_reason_code"] == "training_type_forbidden"
        edit(admin, "/api/v1/admin/groups/" + group["id"], group, deny_actions=[])
        assert claim(worker)["job_id"] == queued["id"]


def test_segmentation_write_requires_matching_explicit_policy_and_no_denial(app, admin, workspace):
    base, text = prepare(app, admin, workspace)
    app.state.settings = replace(app.state.settings, max_upload_bytes=1024 * 1024, max_samples=100)
    data(admin.post(base + "/presets", json={"task_types": ["image_segmentation"]}))
    options = data(admin.get(base + "/job-options"))
    model = next(row for row in options["models"] if row["task_type"] == "image_segmentation")
    dataset = next(row for row in options["datasets"] if row["task_type"] == "image_segmentation")
    payload = {**text, "model_version_id": model["id"], "dataset_version_id": dataset["id"]}

    common = ["training.write", "training.read", "models.read", "datasets.read"]
    group = create_group(admin, name="分割权限", allow_actions=[*common, TEXT])
    member = create_user(admin, group_id=group["id"], allow_actions=[SEGMENTATION])
    data(admin.post(base + "/members", json={"user_id": member["id"], "role": "editor"}))
    group_path = "/api/v1/admin/groups/" + group["id"]
    member_path = "/api/v1/admin/users/" + member["id"]

    with TestClient(app) as client:
        login(client, "member")
        assert data(client.get(base + "/job-options"))["allowed_training_types"] == []
        blocked = client.post(base + "/jobs", json=payload)
        assert blocked.status_code == 403 and blocked.json()["error"]["code"] == "TRAINING_TYPE_FORBIDDEN"

        group = edit(admin, group_path, group, allow_actions=[*common, TEXT, SEGMENTATION])
        assert data(client.get(base + "/job-options"))["allowed_training_types"] == ["image_segmentation"]
        draft = data(client.post(base + "/jobs", json=payload), 201)

        member = edit(admin, member_path, member, deny_actions=[SEGMENTATION])
        assert data(client.get(base + "/job-options"))["allowed_training_types"] == []
        blocked = client.post(base + f"/jobs/{draft['id']}/submit",
                              headers={"If-Match": str(draft["revision"])})
        assert blocked.status_code == 403 and blocked.json()["error"]["code"] == "TRAINING_TYPE_FORBIDDEN"

        edit(admin, member_path, member, deny_actions=[])
        group = edit(admin, group_path, group, deny_actions=[SEGMENTATION])
        blocked = client.post(base + f"/jobs/{draft['id']}/submit",
                              headers={"If-Match": str(draft["revision"])})
        assert blocked.status_code == 403 and blocked.json()["error"]["code"] == "TRAINING_TYPE_FORBIDDEN"

        edit(admin, group_path, group, deny_actions=[])
        assert data(client.post(base + f"/jobs/{draft['id']}/submit",
                               headers={"If-Match": str(draft["revision"])}))["status"] == "queued"


def test_downgrade_rejects_dropping_active_training_restrictions(app, admin):
    import pytest
    from alembic import command
    from sqlalchemy import text
    from model_platform.cli import alembic_config

    create_group(admin, name="不可静默放宽的限制", allow_actions=["training.write", TEXT])
    with app.state.engine.begin() as conn:
        before = conn.scalar(text("SELECT version_num FROM alembic_version"))
    with pytest.raises(RuntimeError, match="训练类型授权"):
        with app.state.engine.begin() as conn:
            command.downgrade(alembic_config(conn), "0021_agent_connections")
    with app.state.engine.begin() as conn:
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == before
