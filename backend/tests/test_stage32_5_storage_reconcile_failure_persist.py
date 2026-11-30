# Stage 32-5 清理失败记录持久化（31-3 残留）：清理失败清单记入
# storage.reconcile 审计事件详情（迁移 0021 给 audit_events 加 details
# JSON 列），对账页进页时经 latest-failures 接口读回最近一次失败记录
# 展示，刷新后仍可见；最近一次清理无失败时返回空清单，旧失败不再展示。
from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import create_user, login
from model_platform.models import AuditEvent
from model_platform.services import storage_reconciliation


def test_migration_0021_round_trip(tmp_path):
    from alembic import command
    from sqlalchemy import inspect

    from model_platform.cli import alembic_config
    from model_platform.database import make_engine

    engine = make_engine(f"sqlite:///{tmp_path / 'mig.sqlite3'}")
    try:
        with engine.begin() as connection:
            config = alembic_config(connection)
            command.upgrade(config, "0020_session_activity")
            assert "details" not in {column["name"] for column in inspect(connection).get_columns("audit_events")}
            command.upgrade(config, "head")
            assert "details" in {column["name"] for column in inspect(connection).get_columns("audit_events")}
            command.downgrade(config, "0020_session_activity")
            assert "details" not in {column["name"] for column in inspect(connection).get_columns("audit_events")}
            command.upgrade(config, "head")
            assert "details" in {column["name"] for column in inspect(connection).get_columns("audit_events")}
    finally:
        engine.dispose()


def _setup_orphans(workspace, settings, names=("orphan-a.bin", "orphan-b.bin", "orphan-c.bin")):
    keys = []
    for name in names:
        path = settings.storage_dir / workspace / "artifacts" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        keys.append(f"{workspace}/artifacts/{name}")
    return sorted(keys)


def _reconcile(admin, workspace, body):
    result = admin.post(f"/api/v1/admin/workspaces/{workspace}/storage/reconcile", json=body)
    assert result.status_code == 200, result.text
    return result.json()["data"]


def _latest_failures(admin, workspace, expected=200):
    result = admin.get(f"/api/v1/admin/workspaces/{workspace}/storage/reconcile/latest-failures")
    assert result.status_code == expected, result.text
    return result.json()["data"]


def _fail_key(monkeypatch, key, exc):
    real_delete = storage_reconciliation.delete_object

    def fake_delete(settings, storage_key):
        if storage_key == key:
            raise exc
        return real_delete(settings, storage_key)

    monkeypatch.setattr(storage_reconciliation, "delete_object", fake_delete)


def test_cleanup_with_failures_persists_and_reads_back(app, admin, workspace, settings, monkeypatch):
    keys = _setup_orphans(workspace, settings)
    _fail_key(monkeypatch, keys[1], PermissionError("拒绝访问：文件被占用"))
    data = _reconcile(admin, workspace, {"dry_run": False, "limit": 100})
    assert data["deleted_count"] == 2
    assert len(data["failed"]) == 1

    latest = _latest_failures(admin, workspace)
    assert latest["workspace_id"] == workspace
    assert len(latest["failed"]) == 1
    assert latest["failed"][0]["storage_key"] == keys[1]
    assert latest["failed"][0]["error_type"] == "PermissionError"
    assert "拒绝访问" in latest["failed"][0]["reason"]
    assert latest["deleted_count"] == 2
    assert latest["remaining_orphan_count"] == 1
    assert latest["reconciled_at"]

    # 失败清单确实落在审计事件详情里（不只接口返回拼装）。
    with app.state.sessions() as db:
        event = db.scalar(select(AuditEvent).where(
            AuditEvent.action == "storage.reconcile",
            AuditEvent.workspace_id == workspace).order_by(
            AuditEvent.created_at.desc(), AuditEvent.id.desc()))
        assert event is not None
        assert event.details["failed"][0]["storage_key"] == keys[1]
        assert event.details["deleted_count"] == 2


def test_fully_failed_cleanup_still_persists(admin, workspace, settings, monkeypatch):
    # 全部失败、一个未删时旧代码不记审计（if deleted 才记），该次清理不留
    # 任何记录、刷新后无从查起；本轮 deleted==0 但 failed 非空时同样记账。
    keys = _setup_orphans(workspace, settings, names=("orphan-a.bin",))
    _fail_key(monkeypatch, keys[0], PermissionError("拒绝访问"))
    data = _reconcile(admin, workspace, {"dry_run": False, "limit": 100})
    assert data["deleted_count"] == 0
    assert len(data["failed"]) == 1
    latest = _latest_failures(admin, workspace)
    assert len(latest["failed"]) == 1
    assert latest["failed"][0]["storage_key"] == keys[0]
    assert latest["deleted_count"] == 0
    assert latest["remaining_orphan_count"] == 1


def test_successful_cleanup_clears_previous_failures(admin, workspace, settings, monkeypatch):
    keys = _setup_orphans(workspace, settings)
    _fail_key(monkeypatch, keys[1], PermissionError("拒绝访问"))
    first = _reconcile(admin, workspace, {"dry_run": False, "limit": 100})
    assert len(first["failed"]) == 1
    assert len(_latest_failures(admin, workspace)["failed"]) == 1
    # 取消失败注入后重清：上次失败的文件被删掉，最近一次清理无失败，
    # 读回为空——旧失败不再展示（那些文件已删，不再是失败）。
    monkeypatch.undo()
    second = _reconcile(admin, workspace, {"dry_run": False, "limit": 100})
    assert second["deleted_count"] == 1
    assert second["failed"] == []
    latest = _latest_failures(admin, workspace)
    assert latest["failed"] == []
    assert latest["deleted_count"] == 1


def test_latest_failures_empty_without_record(admin, workspace):
    latest = _latest_failures(admin, workspace)
    assert latest["workspace_id"] == workspace
    assert latest["failed"] == []
    assert latest["skipped_failed"] == []
    assert latest["deleted_count"] == 0
    assert latest["reconciled_at"] is None


def test_latest_failures_unknown_workspace_404_and_non_admin_403(app, admin, workspace):
    result = admin.get("/api/v1/admin/workspaces/ws_missing/storage/reconcile/latest-failures")
    assert result.status_code == 404, result.text
    create_user(admin, account="member")
    with TestClient(app) as member:
        login(member, "member")
        assert member.get(
            f"/api/v1/admin/workspaces/{workspace}/storage/reconcile/latest-failures").status_code == 403
