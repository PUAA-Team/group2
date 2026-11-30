# Stage 24-1 存储对账清理（23-3 残留）：
# 干跑只预览不删文件；确认清理删孤儿、留记账文件；缺失记账只报告不删行；
# 进行中上传的暂存文件跳过；含路径分隔符的空间标识拒绝。
from sqlalchemy import select

from model_platform.governance_models import StoredObject
from model_platform.models import AuditEvent, User
from model_platform.services.storage_reconciliation import reconcile_workspace_storage


def _setup_files(admin, workspace, settings):
    ws_dir = settings.storage_dir / workspace
    orphan = ws_dir / "artifacts" / "orphan.zip"
    orphan.parent.mkdir(parents=True, exist_ok=True)
    orphan.write_bytes(b"orphan")
    kept_key = f"{workspace}/artifacts/kept.zip"
    kept = ws_dir / "artifacts" / "kept.zip"
    kept.write_bytes(b"kept")
    return orphan, kept, kept_key


def _add_record(app, workspace, key):
    with app.state.sessions() as db:
        db.add(StoredObject(id="artifact:kept", workspace_id=workspace, owner_id=None, group_id=None,
                            kind="artifact", object_id="kept", storage_key=key, size_bytes=4))
        db.commit()


def _reconcile(admin, workspace, dry_run):
    result = admin.post(f"/api/v1/admin/workspaces/{workspace}/storage/reconcile",
                        json={"dry_run": dry_run})
    assert result.status_code == 200, result.text
    return result.json()["data"]


def test_reconcile_dry_run_lists_orphans_without_deleting(app, admin, workspace, settings):
    orphan, kept, kept_key = _setup_files(admin, workspace, settings)
    _add_record(app, workspace, kept_key)

    data = _reconcile(admin, workspace, True)
    assert data["dry_run"] is True
    assert data["orphan_count"] == 1
    assert data["orphans"][0]["storage_key"] == f"{workspace}/artifacts/orphan.zip"
    assert data["orphans"][0]["size_bytes"] == 6
    assert data["missing_count"] == 0
    assert data["deleted_count"] == 0
    assert orphan.is_file() and kept.is_file()
    with app.state.sessions() as db:
        assert db.scalar(select(AuditEvent).where(
            AuditEvent.action == "storage.reconcile")) is None


def test_reconcile_confirm_deletes_orphans_keeps_recorded_files(app, admin, workspace, settings):
    orphan, kept, kept_key = _setup_files(admin, workspace, settings)
    _add_record(app, workspace, kept_key)
    # 再放一个孤儿在独立子目录：清理后空目录应一并剪掉
    nested_orphan = settings.storage_dir / workspace / "tmp" / "stray.bin"
    nested_orphan.parent.mkdir(parents=True, exist_ok=True)
    nested_orphan.write_bytes(b"stray")

    data = _reconcile(admin, workspace, False)
    assert data["dry_run"] is False
    assert data["orphan_count"] == 2
    assert data["deleted_count"] == 2
    assert data["failed"] == []
    assert not orphan.exists()
    assert not nested_orphan.exists()
    assert not (settings.storage_dir / workspace / "tmp").exists()
    assert kept.is_file()
    with app.state.sessions() as db:
        assert db.scalar(select(StoredObject).where(
            StoredObject.storage_key == kept_key)) is not None
        assert db.scalar(select(AuditEvent).where(
            AuditEvent.action == "storage.reconcile",
            AuditEvent.target_id == workspace)) is not None


def test_reconcile_reports_missing_records_without_deleting_rows(app, admin, workspace, settings):
    missing_key = f"{workspace}/artifacts/gone.zip"
    _add_record(app, workspace, missing_key)
    # 磁盘上没有 gone.zip 对应的文件：只报告，不删记账行
    data = _reconcile(admin, workspace, True)
    assert data["missing_count"] == 1
    assert data["missing"] == [missing_key]
    with app.state.sessions() as db:
        assert db.scalar(select(StoredObject).where(
            StoredObject.storage_key == missing_key)) is not None


def test_reconcile_skips_in_flight_upload_staging_files(app, admin, workspace, settings):
    ws_dir = settings.storage_dir / workspace
    staged = ws_dir / "artifacts" / "exec1.upload"
    staged.parent.mkdir(parents=True, exist_ok=True)
    staged.write_bytes(b"part")
    uuid_staged = ws_dir / "artifacts" / "exec1.0123456789abcdef0123456789abcdef.zip"
    uuid_staged.write_bytes(b"part")

    data = _reconcile(admin, workspace, False)
    assert data["orphan_count"] == 0
    assert data["deleted_count"] == 0
    assert len(data["skipped"]) == 2
    assert staged.is_file() and uuid_staged.is_file()


def test_reconcile_unknown_workspace_returns_404(admin):
    result = admin.post("/api/v1/admin/workspaces/no-such-ws/storage/reconcile",
                        json={"dry_run": True})
    assert result.status_code == 404


def test_reconcile_rejects_workspace_id_with_path_separator(app, settings):
    with app.state.sessions() as db:
        actor = db.scalar(select(User).where(User.account == "owner"))
        try:
            reconcile_workspace_storage(db, settings, actor, "../escape", dry_run=True)
        except Exception as exc:  # noqa: BLE001 - 断言错误码即可
            assert getattr(exc, "status", None) == 422
            assert not (settings.storage_dir.parent / "escape").exists()
        else:
            raise AssertionError("含路径分隔符的空间标识应被拒绝")
