# Stage 31-3 存储对账清理失败文件跳过与失败原因记录（28-4 残留）：
# 清理失败清单附异常类型与原因摘要（消息过长截断）；重复清理可传
# skip_keys 跳过上次失败的文件（默认由前端勾选），跳过的文件不重试、
# 不再记失败，仍在磁盘、仍计入剩余数；不传 skip_keys 时再次尝试。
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


def _fail_key(monkeypatch, key, exc):
    real_delete = storage_reconciliation.delete_object

    def fake_delete(settings, storage_key):
        if storage_key == key:
            raise exc
        return real_delete(settings, storage_key)

    monkeypatch.setattr(storage_reconciliation, "delete_object", fake_delete)


def test_cleanup_failure_records_error_type_and_reason(admin, workspace, settings, monkeypatch):
    keys = _setup_orphans(workspace, settings)
    _fail_key(monkeypatch, keys[1], PermissionError("拒绝访问：文件被占用"))
    data = _reconcile(admin, workspace, {"dry_run": False, "limit": 100})
    assert data["deleted_count"] == 2
    assert len(data["failed"]) == 1
    failed = data["failed"][0]
    assert failed["storage_key"] == keys[1]
    assert failed["error_type"] == "PermissionError"
    assert "拒绝访问" in failed["reason"]
    assert data["skipped_failed"] == []
    assert data["remaining_orphan_count"] == 1
    assert not (settings.storage_dir / keys[0]).exists()
    assert (settings.storage_dir / keys[1]).is_file()
    assert not (settings.storage_dir / keys[2]).exists()


def test_long_failure_message_is_truncated(admin, workspace, settings, monkeypatch):
    keys = _setup_orphans(workspace, settings, names=("orphan-a.bin",))
    _fail_key(monkeypatch, keys[0], OSError("x" * 500))
    data = _reconcile(admin, workspace, {"dry_run": False, "limit": 100})
    assert data["deleted_count"] == 0
    assert len(data["failed"]) == 1
    assert data["failed"][0]["error_type"] == "OSError"
    assert len(data["failed"][0]["reason"]) == 201
    assert data["failed"][0]["reason"].endswith("…")
    assert data["remaining_orphan_count"] == 1


def test_skip_keys_skips_failed_files_and_retry_without_skip_retries(
        admin, workspace, settings, monkeypatch):
    keys = _setup_orphans(workspace, settings)
    _fail_key(monkeypatch, keys[1], PermissionError("拒绝访问"))
    first = _reconcile(admin, workspace, {"dry_run": False, "limit": 100})
    assert first["deleted_count"] == 2
    assert len(first["failed"]) == 1
    assert first["remaining_orphan_count"] == 1

    skipped = _reconcile(admin, workspace, {"dry_run": False, "limit": 100, "skip_keys": [keys[1]]})
    assert skipped["deleted_count"] == 0
    assert skipped["failed"] == []
    assert [item["storage_key"] for item in skipped["skipped_failed"]] == [keys[1]]
    # 跳过的文件仍在磁盘，仍计入剩余数；下一批不再重复尝试它。
    assert skipped["remaining_orphan_count"] == 1
    assert (settings.storage_dir / keys[1]).is_file()

    retried = _reconcile(admin, workspace, {"dry_run": False, "limit": 100})
    assert retried["deleted_count"] == 0
    assert len(retried["failed"]) == 1
    assert retried["failed"][0]["storage_key"] == keys[1]
    assert retried["skipped_failed"] == []
    assert retried["remaining_orphan_count"] == 1


def test_reconcile_rejects_invalid_skip_keys(admin, workspace):
    for body in ({"dry_run": False, "skip_keys": ["k"] * 1001},
                 {"dry_run": False, "skip_keys": [123]},
                 {"dry_run": False, "skip_keys": [""]},
                 {"dry_run": False, "skip_keys": ["a", "a"]},
                 {"dry_run": False, "skip_keys": ["x" * 1001]}):
        result = admin.post(f"/api/v1/admin/workspaces/{workspace}/storage/reconcile", json=body)
        assert result.status_code == 422, result.text


def test_dry_run_ignores_skip_keys(admin, workspace, settings):
    keys = _setup_orphans(workspace, settings)
    data = _reconcile(admin, workspace, {"dry_run": True, "skip_keys": [keys[0]]})
    assert data["orphan_count"] == 3
    assert len(data["orphans"]) == 3
    assert data["deleted_count"] == 0
    assert data["failed"] == []
    assert data["skipped_failed"] == []
    assert data["remaining_orphan_count"] == 3
    for key in keys:
        assert (settings.storage_dir / key).is_file()
