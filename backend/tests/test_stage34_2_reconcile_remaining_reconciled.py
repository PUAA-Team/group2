# Stage 34-2 上次清理失败分区剩余数按磁盘现状核对（33-2 残留）：
# latest_reconcile_failures 读回时 failed / skipped_failed 两路清单已按
# 磁盘现状核对（33-2），但 remaining_orphan_count 仍是该次清理当时的历史
# 计数；经其他路径被删的失败文件不再出现在分区里，分区里的失败数与该
# 计数可能不一致。本轮 remaining_orphan_count 改为核对后的值（历史剩余
# 数减去两路清单里已确认不在磁盘的文件数，下限 0）；deleted_count 与
# 审计事件详情里的原始记录不变。
from sqlalchemy import select

from model_platform.models import AuditEvent
from model_platform.services import storage_reconciliation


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


def test_remaining_drops_when_failed_file_deleted_elsewhere(app, admin, workspace, settings, monkeypatch):
    """失败文件经其他路径被删后，剩余数随之减少：历史剩余 1，清单里唯一
    的失败文件已不在磁盘，核对后剩余数为 0；deleted_count 仍是历史值，
    审计详情原始记录不变。"""
    keys = _setup_orphans(workspace, settings)
    _fail_key(monkeypatch, keys[1], PermissionError("拒绝访问：文件被占用"))
    data = _reconcile(admin, workspace, {"dry_run": False, "limit": 100})
    assert data["deleted_count"] == 2
    assert data["remaining_orphan_count"] == 1
    assert len(_latest_failures(admin, workspace)["failed"]) == 1
    (settings.storage_dir / keys[1]).unlink()
    latest = _latest_failures(admin, workspace)
    assert latest["failed"] == []
    assert latest["remaining_orphan_count"] == 0, "清单里唯一失败文件已不在磁盘，剩余数应由 1 降为 0"
    assert latest["deleted_count"] == 2, "deleted_count 仍是该次清理当时的计数"
    with app.state.sessions() as db:
        event = db.scalar(select(AuditEvent).where(
            AuditEvent.action == "storage.reconcile",
            AuditEvent.workspace_id == workspace).order_by(
            AuditEvent.created_at.desc(), AuditEvent.id.desc()))
        assert len(event.details["failed"]) == 1
        assert event.details["remaining_orphan_count"] == 1, "审计详情里的历史计数不变"


def test_remaining_drops_only_for_skipped_file_deleted(admin, workspace, settings, monkeypatch):
    """只删跳过文件时剩余数同样减少：首轮跳过 a、b 失败、c 删除，历史剩余 2；
    经其他路径删掉跳过的 a 后，失败清单不变，剩余数由 2 降为 1。"""
    keys = _setup_orphans(workspace, settings)
    _fail_key(monkeypatch, keys[1], PermissionError("拒绝访问：文件被占用"))
    data = _reconcile(admin, workspace, {"dry_run": False, "limit": 100, "skip_keys": [keys[0]]})
    assert data["deleted_count"] == 1
    assert data["remaining_orphan_count"] == 2
    latest = _latest_failures(admin, workspace)
    assert [item["storage_key"] for item in latest["failed"]] == [keys[1]]
    assert [item["storage_key"] for item in latest["skipped_failed"]] == [keys[0]]
    assert latest["remaining_orphan_count"] == 2
    (settings.storage_dir / keys[0]).unlink()
    latest = _latest_failures(admin, workspace)
    assert [item["storage_key"] for item in latest["failed"]] == [keys[1]]
    assert latest["skipped_failed"] == []
    assert latest["remaining_orphan_count"] == 1, "只删跳过文件，剩余数只减 1"
    assert latest["deleted_count"] == 1


def test_remaining_unchanged_when_files_still_on_disk(admin, workspace, settings, monkeypatch):
    """文件仍在磁盘时剩余数不变：核对不扣减，返回历史剩余数。"""
    keys = _setup_orphans(workspace, settings)
    _fail_key(monkeypatch, keys[1], PermissionError("拒绝访问：文件被占用"))
    data = _reconcile(admin, workspace, {"dry_run": False, "limit": 100})
    assert data["remaining_orphan_count"] == 1
    latest = _latest_failures(admin, workspace)
    assert len(latest["failed"]) == 1
    assert latest["remaining_orphan_count"] == 1
