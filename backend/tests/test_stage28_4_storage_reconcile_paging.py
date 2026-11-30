# Stage 28-4 存储对账孤儿表分页/分批清理（25-5 残留）：
# 预览按 limit/offset 分页（默认每页 100），分页不重不漏；清理按批次
# 只删排序后前 limit 个孤儿并返回剩余数，重复调用可清完；非法
# limit/offset 拒绝。
from model_platform.governance_models import StoredObject

TOTAL = 250


def _setup_orphans(workspace, settings, count=TOTAL):
    ws_dir = settings.storage_dir / workspace
    keys = []
    for i in range(count):
        name = f"orphan-{i:03d}.bin"
        path = ws_dir / "artifacts" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        keys.append(f"{workspace}/artifacts/{name}")
    # 一个记账文件：分页与分批清理都不应动它
    kept = ws_dir / "artifacts" / "kept.zip"
    kept.write_bytes(b"kept")
    return sorted(keys), kept


def _add_record(app, workspace, key):
    with app.state.sessions() as db:
        db.add(StoredObject(id="artifact:kept", workspace_id=workspace, owner_id=None, group_id=None,
                            kind="artifact", object_id="kept", storage_key=key, size_bytes=4))
        db.commit()


def _reconcile(admin, workspace, body):
    result = admin.post(f"/api/v1/admin/workspaces/{workspace}/storage/reconcile", json=body)
    assert result.status_code == 200, result.text
    return result.json()["data"]


def test_reconcile_preview_pages_cover_all_orphans_without_overlap(app, admin, workspace, settings):
    keys, kept = _setup_orphans(workspace, settings)
    _add_record(app, workspace, f"{workspace}/artifacts/kept.zip")

    seen = []
    for offset in (0, 100, 200):
        data = _reconcile(admin, workspace, {"dry_run": True, "limit": 100, "offset": offset})
        assert data["orphan_count"] == TOTAL
        assert data["orphan_offset"] == offset
        assert data["orphan_limit"] == 100
        assert data["orphan_size_bytes"] == TOTAL  # 每孤儿 1 字节，全量总数不变
        assert data["deleted_count"] == 0
        assert data["remaining_orphan_count"] == TOTAL
        seen.extend(item["storage_key"] for item in data["orphans"])
    assert len(seen) == TOTAL
    assert sorted(seen) == keys
    assert kept.is_file()


def test_reconcile_preview_defaults_to_first_page_of_100(app, admin, workspace, settings):
    _setup_orphans(workspace, settings)
    _add_record(app, workspace, f"{workspace}/artifacts/kept.zip")
    data = _reconcile(admin, workspace, {"dry_run": True})
    assert len(data["orphans"]) == 100
    assert data["orphan_count"] == TOTAL
    assert data["orphan_offset"] == 0
    assert data["orphan_limit"] == 100
    assert data["orphans"][0]["storage_key"] == f"{workspace}/artifacts/orphan-000.bin"


def test_reconcile_preview_offset_beyond_total_returns_empty_page(app, admin, workspace, settings):
    _setup_orphans(workspace, settings)
    _add_record(app, workspace, f"{workspace}/artifacts/kept.zip")
    data = _reconcile(admin, workspace, {"dry_run": True, "limit": 100, "offset": 300})
    assert data["orphans"] == []
    assert data["orphan_count"] == TOTAL


def test_reconcile_batch_cleanup_returns_remaining_and_finishes_in_batches(
        app, admin, workspace, settings):
    keys, kept = _setup_orphans(workspace, settings)
    _add_record(app, workspace, f"{workspace}/artifacts/kept.zip")

    first = _reconcile(admin, workspace, {"dry_run": False, "limit": 100})
    assert first["deleted_count"] == 100
    assert first["failed"] == []
    assert first["remaining_orphan_count"] == 150
    assert len(first["orphans"]) == 100
    for key in keys[:100]:
        assert not (settings.storage_dir / key).exists()
    assert (settings.storage_dir / keys[100]).is_file()

    second = _reconcile(admin, workspace, {"dry_run": False, "limit": 100})
    assert second["deleted_count"] == 100
    assert second["remaining_orphan_count"] == 50

    third = _reconcile(admin, workspace, {"dry_run": False, "limit": 100})
    assert third["deleted_count"] == 50
    assert third["remaining_orphan_count"] == 0
    assert kept.is_file()
    for key in keys:
        assert not (settings.storage_dir / key).exists()


def test_reconcile_rejects_invalid_limit_or_offset(admin, workspace):
    for body in ({"dry_run": True, "limit": 0}, {"dry_run": True, "limit": 1001},
                 {"dry_run": True, "offset": -1}):
        result = admin.post(f"/api/v1/admin/workspaces/{workspace}/storage/reconcile", json=body)
        assert result.status_code == 422, result.text
