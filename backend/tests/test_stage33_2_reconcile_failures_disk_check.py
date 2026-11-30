# Stage 33-2 上次清理失败分区按磁盘现状核对（32-5 残留）：失败清单记在
# storage.reconcile 审计事件详情里是清理当时的快照；文件若在清理后经
# 其他路径（资产删除等）被删掉，下一次清理前不应再显示在“上次清理失败”
# 分区里。latest_reconcile_failures 读回时按 storage_key 核对磁盘现状，
# 已不在磁盘的文件不再返回；核对失败（路径无法解析、越界、读盘异常）
# 时保留原记录，不静默丢弃；deleted_count 仍是该次清理当时的计数，不随
# 核对改写；remaining_orphan_count 自 34-2 起同样按磁盘现状核对（历史剩余
# 数减去两路清单里已确认不在磁盘的文件数），不再是历史计数。
from pathlib import Path

from sqlalchemy import select

from conftest import create_user, login
from model_platform.models import AuditEvent
from model_platform.services import storage_reconciliation
from model_platform.services.storage_reconciliation import _still_on_disk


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


def test_deleted_after_cleanup_no_longer_shown(app, admin, workspace, settings, monkeypatch):
    keys = _setup_orphans(workspace, settings)
    _fail_key(monkeypatch, keys[1], PermissionError("拒绝访问：文件被占用"))
    data = _reconcile(admin, workspace, {"dry_run": False, "limit": 100})
    assert data["deleted_count"] == 2
    assert len(_latest_failures(admin, workspace)["failed"]) == 1
    # 失败文件经其他路径被删掉（模拟资产删除等），未再触发清理。
    (settings.storage_dir / keys[1]).unlink()
    latest = _latest_failures(admin, workspace)
    assert latest["failed"] == [], "已不在磁盘的失败文件不应再显示在分区里"
    # stage 34-2：remaining_orphan_count 不再是历史计数——清单里唯一的失败
    # 文件已不在磁盘，核对后剩余数由 1 降为 0；deleted_count 仍是该次清理
    # 当时的值，不随核对改写。
    assert latest["deleted_count"] == 2
    assert latest["remaining_orphan_count"] == 0
    # 审计事件详情里的原始记录不变（核对只影响读回，不改写历史）。
    with app.state.sessions() as db:
        event = db.scalar(select(AuditEvent).where(
            AuditEvent.action == "storage.reconcile",
            AuditEvent.workspace_id == workspace).order_by(
            AuditEvent.created_at.desc(), AuditEvent.id.desc()))
        assert len(event.details["failed"]) == 1
        assert event.details["failed"][0]["storage_key"] == keys[1]


def test_still_on_disk_failed_and_skipped_are_kept(app, admin, workspace, settings, monkeypatch):
    keys = _setup_orphans(workspace, settings)
    _fail_key(monkeypatch, keys[1], PermissionError("拒绝访问：文件被占用"))
    # 首轮跳过 a、b 失败、c 删除：审计详情同时记 failed 与 skipped_failed。
    data = _reconcile(admin, workspace, {"dry_run": False, "limit": 100, "skip_keys": [keys[0]]})
    assert data["deleted_count"] == 1
    assert len(data["failed"]) == 1
    assert len(data["skipped_failed"]) == 1
    latest = _latest_failures(admin, workspace)
    assert [item["storage_key"] for item in latest["failed"]] == [keys[1]]
    assert [item["storage_key"] for item in latest["skipped_failed"]] == [keys[0]]
    # 只删跳过的文件：跳过记录不再返回，仍在磁盘的失败文件保留。
    (settings.storage_dir / keys[0]).unlink()
    latest = _latest_failures(admin, workspace)
    assert [item["storage_key"] for item in latest["failed"]] == [keys[1]]
    assert latest["skipped_failed"] == []


def test_still_on_disk_missing_escaping_and_stat_error(tmp_path, monkeypatch):
    root = tmp_path / "storage"
    target = root / "ws" / "a.bin"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"x")
    assert _still_on_disk(root, "ws/a.bin") is True
    assert _still_on_disk(root, "ws/missing.bin") is False, "不在磁盘的 key 应判为不存在"
    assert _still_on_disk(root, "../outside.bin") is True, "越界 key 不作磁盘判定，保留记录"
    assert _still_on_disk(root, "/etc/passwd") is True, "绝对路径 key 不作磁盘判定，保留记录"
    real_stat = Path.stat

    def flaky_stat(self, *args, **kwargs):
        if self == target:
            raise PermissionError("无权限")
        return real_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", flaky_stat)
    assert _still_on_disk(root, "ws/a.bin") is True, "读盘异常时保留记录，不静默丢弃"
