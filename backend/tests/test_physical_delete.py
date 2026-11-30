# Stage 23-3 资产/项目物理删除与工作空间清空后删除：
# 删除后数据库行与磁盘文件均不存在、审计有记录、未归档资产不可物理删除；
# 项目有关联任务时不可删除；空间删除时残留的记账文件与无记账杂文件一并清除。
import io

from sqlalchemy import select

from conftest import model_payload
from model_platform.governance_models import StoredObject
from model_platform.models import AuditEvent, DatasetVersion
from test_controlled_model_upload import make_weights_zip
from test_jobs import prepare


def _upload_dataset_version(admin, workspace):
    ds = admin.post(f"/api/v1/workspaces/{workspace}/datasets",
                    json={"name": "待删数据", "task_type": "text_classification"}).json()["data"]
    created = admin.post(f"/api/v1/workspaces/{workspace}/datasets/{ds['id']}/versions",
                         files={"file": ("sample.csv", io.BytesIO("text,label\n好,正向\n坏,负向\n".encode("utf-8")), "text/csv")})
    assert created.status_code == 201, created.text
    return ds, created.json()["data"]


def test_delete_dataset_cleans_version_file_and_storage_row(app, admin, workspace, settings):
    ds, version = _upload_dataset_version(admin, workspace)
    storage_file = settings.storage_dir / workspace / ds["id"] / f"{version['id']}.csv"
    assert storage_file.is_file()
    with app.state.sessions() as db:
        assert db.scalar(select(StoredObject).where(StoredObject.object_id == version["id"])) is not None

    # 未归档时拒绝物理删除
    assert admin.delete(f"/api/v1/workspaces/{workspace}/datasets/{ds['id']}").status_code == 409
    assert storage_file.is_file()

    latest = admin.get(f"/api/v1/workspaces/{workspace}/datasets/{ds['id']}").json()["data"]
    assert admin.post(f"/api/v1/workspaces/{workspace}/datasets/{ds['id']}/archive",
                      json={"revision": latest["revision"], "archived": True}).status_code == 200
    assert admin.delete(f"/api/v1/workspaces/{workspace}/datasets/{ds['id']}").status_code == 200

    # 数据库行与磁盘文件均不存在
    assert not storage_file.exists()
    with app.state.sessions() as db:
        assert db.scalar(select(DatasetVersion).where(DatasetVersion.id == version["id"])) is None
        assert db.scalar(select(StoredObject).where(StoredObject.object_id == version["id"])) is None
        assert db.scalar(select(AuditEvent).where(
            AuditEvent.action == "datasets.delete", AuditEvent.target_id == ds["id"])) is not None


def test_workspace_delete_cleans_leftover_storage_files_and_directory(app, admin, workspace, settings):
    ws = admin.post("/api/v1/workspaces", json={"name": "待删空间"}).json()["data"]
    ws_id = ws["id"]
    ws_dir = settings.storage_dir / ws_id
    # 模拟残留的记账文件（崩溃上传/历史路径留下的 StoredObject）与无记账杂文件
    leftover_key = f"{ws_id}/artifacts/leftover.zip"
    leftover_file = ws_dir / "artifacts" / "leftover.zip"
    leftover_file.parent.mkdir(parents=True, exist_ok=True)
    leftover_file.write_bytes(b"leftover")
    stray_file = ws_dir / "stray.upload"
    stray_file.write_bytes(b"stray")
    with app.state.sessions() as db:
        db.add(StoredObject(id="artifact:leftover", workspace_id=ws_id, owner_id=None, group_id=None,
                            kind="artifact", object_id="leftover", storage_key=leftover_key, size_bytes=8))
        db.commit()

    deleted = admin.delete(f"/api/v1/workspaces/{ws_id}", params={"confirm_name": "待删空间"},
                           headers={"If-Match": str(ws["revision"])})
    assert deleted.status_code == 200, deleted.text
    assert not leftover_file.exists()
    assert not stray_file.exists()
    assert not ws_dir.exists()
    with app.state.sessions() as db:
        assert db.scalar(select(StoredObject).where(StoredObject.workspace_id == ws_id)) is None
        assert db.scalar(select(AuditEvent).where(
            AuditEvent.action == "workspaces.delete", AuditEvent.target_id == ws_id)) is not None


def test_project_delete_blocked_while_jobs_exist(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    prj = admin.post(base + "/projects", json={"name": "有关联任务的项目"}).json()["data"]
    created = admin.post(base + "/jobs", json={**payload, "project_id": prj["id"]})
    assert created.status_code == 201, created.text

    assert admin.post(base + f"/projects/{prj['id']}/archive", json={"archived": True},
                      headers={"If-Match": str(prj["revision"])}).status_code == 200
    blocked = admin.delete(base + f"/projects/{prj['id']}")
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "PROJECT_IN_USE"


def test_delete_model_cleans_storage_row(app, admin, workspace, settings):
    mdl = admin.post(f"/api/v1/workspaces/{workspace}/models", json=model_payload(name="待删模型")).json()["data"]
    uploaded = admin.post(f"/api/v1/workspaces/{workspace}/models/{mdl['id']}/versions/upload",
                          data={"version": "v1"},
                          files={"file": ("w.zip", io.BytesIO(make_weights_zip()), "application/zip")})
    assert uploaded.status_code == 201, uploaded.text
    ver = uploaded.json()["data"]
    storage_file = settings.storage_dir / workspace / "imported-models" / f"{ver['id']}.zip"
    assert storage_file.is_file()
    with app.state.sessions() as db:
        assert db.scalar(select(StoredObject).where(StoredObject.object_id == ver["id"])) is not None
    assert admin.post(f"/api/v1/workspaces/{workspace}/models/{mdl['id']}/archive",
                      json={"revision": mdl["revision"], "archived": True}).status_code == 200
    assert admin.delete(f"/api/v1/workspaces/{workspace}/models/{mdl['id']}").status_code == 200
    assert not storage_file.exists()
    with app.state.sessions() as db:
        assert db.scalar(select(StoredObject).where(StoredObject.object_id == ver["id"])) is None
        assert db.scalar(select(AuditEvent).where(
            AuditEvent.action == "models.delete", AuditEvent.target_id == mdl["id"])) is not None
