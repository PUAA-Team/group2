# Stage 35-5：存储对账扫描分批遍历（24-1/25-5 残留）：
# 扫描由全量建磁盘字典改走按 storage_key 排序的惰性分批走访（每批 1000 条
# 路径），孤儿计数与总大小流式累加、只保留所取页内的孤儿条目，缺失记账
# 由记账集合逐个划掉磁盘上见到的 key 得到；返回结果（孤儿页、计数、
# 总大小、缺失记账、跳过暂存）应与旧的全量扫描逐字一致，分页与分批
# 清理行为不变。
from model_platform.governance_models import StoredObject
from model_platform.services.storage_reconciliation import (
    _is_staged_upload,
    reconcile_workspace_storage,
    scan_workspace_storage,
)


def _legacy_scan(settings, workspace, recorded, orphan_limit=100, orphan_offset=0):
    """旧的全量扫描口径（建磁盘字典、全量排序后切片），仅作对照。"""
    root = settings.storage_dir / workspace
    storage_root = settings.storage_dir.resolve()
    on_disk = {}
    skipped = []
    if root.is_dir():
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            key = path.relative_to(storage_root).as_posix()
            if _is_staged_upload(path):
                skipped.append({"storage_key": key, "reason": "进行中的上传暂存文件"})
                continue
            on_disk[key] = path
    all_orphans = sorted(set(on_disk) - recorded)
    page = (all_orphans[orphan_offset:orphan_offset + orphan_limit]
            if orphan_limit is not None else all_orphans[orphan_offset:])
    orphans = [{"storage_key": key, "size_bytes": on_disk[key].stat().st_size} for key in page]
    missing = sorted(recorded - set(on_disk))
    # stage 36-3：skipped 只保留前 100 条并另附全量总数，与新实现同一口径。
    # stage 37-1：missing 同样只保留前 100 条并另附全量总数。
    return {"workspace_id": workspace, "orphans": orphans, "missing": missing[:100],
            "skipped": skipped[:100], "skipped_count": len(skipped), "orphan_count": len(all_orphans),
            "orphan_offset": orphan_offset, "orphan_limit": orphan_limit,
            "missing_count": len(missing), "orphan_size_bytes": sum(
                on_disk[key].stat().st_size for key in all_orphans)}


def _add_record(app, workspace, key, row_id):
    with app.state.sessions() as db:
        db.add(StoredObject(id=row_id, workspace_id=workspace, owner_id=None, group_id=None,
                            kind="artifact", object_id=row_id, storage_key=key, size_bytes=4))
        db.commit()


def _scan(app, settings, workspace, orphan_limit=100, orphan_offset=0):
    with app.state.sessions() as db:
        return scan_workspace_storage(db, settings, workspace,
                                      orphan_limit=orphan_limit, orphan_offset=orphan_offset)


def _setup_large_workspace(app, settings, workspace, count=1200):
    """1200 个孤儿（跨多层子目录）+ 1 个记账文件 + 1 条缺失记账 + 2 个暂存文件。"""
    ws_dir = settings.storage_dir / workspace
    keys = []
    for i in range(count):
        name = f"orphan-{i:04d}.bin"
        path = ws_dir / "artifacts" / f"shard-{i % 10}" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        keys.append(f"{workspace}/artifacts/shard-{i % 10}/{name}")
    kept = ws_dir / "artifacts" / "kept.zip"
    kept.write_bytes(b"kept")
    # 暂存文件：一个 .upload 后缀，一个 {id}.{uuid}.zip 命名（32 位 hex）
    staged_upload = ws_dir / "artifacts" / "part.upload"
    staged_upload.write_bytes(b"u")
    staged_zip = ws_dir / "artifacts" / ("exec-aaa" + "." + "a" * 32 + ".zip")
    staged_zip.write_bytes(b"u")
    recorded = {f"{workspace}/artifacts/kept.zip", f"{workspace}/artifacts/gone.zip",
                f"{workspace}/artifacts/part.upload"}
    _add_record(app, workspace, f"{workspace}/artifacts/kept.zip", "artifact:kept")
    _add_record(app, workspace, f"{workspace}/artifacts/gone.zip", "artifact:gone")
    _add_record(app, workspace, f"{workspace}/artifacts/part.upload", "artifact:staged")
    return sorted(keys), recorded


def test_batched_scan_matches_full_scan_on_large_workspace(app, settings, workspace):
    keys, recorded = _setup_large_workspace(app, settings, workspace)
    # 覆盖默认页、跨批边界页（第 1000 条在第二批）、尾页与超量偏移
    for limit, offset in ((100, 0), (100, 1000), (100, 1100), (250, 950), (100, 2000)):
        got = _scan(app, settings, workspace, orphan_limit=limit, orphan_offset=offset)
        want = _legacy_scan(settings, workspace, recorded,
                            orphan_limit=limit, orphan_offset=offset)
        assert got == want, f"limit={limit} offset={offset} 时分批扫描与全量扫描不一致"
    assert _scan(app, settings, workspace)["orphan_count"] == 1200
    assert [item["storage_key"] for item in _scan(app, settings, workspace, orphan_limit=None)["orphans"]] == keys


def test_batched_scan_keeps_string_sort_order_for_tricky_names(app, settings, workspace):
    # "a-b" 与 "a/x"：字符串排序是 "a-b" < "a/x"，与 Path 按分段排序的结果不同；
    # 孤儿分页按 storage_key 字符串排序，分批走访必须与之一致。
    ws_dir = settings.storage_dir / workspace
    for rel in ("a-b", "a/x", "a0", "a/0", "a-1"):
        path = ws_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
    got = _scan(app, settings, workspace, orphan_limit=None)
    assert [item["storage_key"] for item in got["orphans"]] == [
        f"{workspace}/a-1", f"{workspace}/a-b", f"{workspace}/a/0",
        f"{workspace}/a/x", f"{workspace}/a0"]
    assert got == _legacy_scan(settings, workspace, set(), orphan_limit=None)


def test_batched_scan_missing_and_skipped_match_full_scan(app, settings, workspace):
    keys, recorded = _setup_large_workspace(app, settings, workspace, count=50)
    got = _scan(app, settings, workspace, orphan_limit=10)
    want = _legacy_scan(settings, workspace, recorded, orphan_limit=10)
    assert got["missing"] == want["missing"] == [
        f"{workspace}/artifacts/gone.zip", f"{workspace}/artifacts/part.upload"]
    assert got["missing_count"] == 2
    assert got["skipped"] == want["skipped"]
    assert len(got["skipped"]) == 2
    assert got["orphan_size_bytes"] == 50


def test_batch_cleanup_still_finishes_in_batches(app, admin, settings, workspace):
    keys, recorded = _setup_large_workspace(app, settings, workspace, count=250)

    def _reconcile(body):
        result = admin.post(f"/api/v1/admin/workspaces/{workspace}/storage/reconcile", json=body)
        assert result.status_code == 200, result.text
        return result.json()["data"]

    first = _reconcile({"dry_run": False, "limit": 100})
    assert first["deleted_count"] == 100
    assert first["remaining_orphan_count"] == 150
    second = _reconcile({"dry_run": False, "limit": 100})
    assert second["deleted_count"] == 100
    assert second["remaining_orphan_count"] == 50
    third = _reconcile({"dry_run": False, "limit": 100})
    assert third["deleted_count"] == 50
    assert third["remaining_orphan_count"] == 0
    assert _scan(app, settings, workspace)["orphan_count"] == 0
    assert (settings.storage_dir / f"{workspace}/artifacts/kept.zip").is_file()
    # stage 36-4：分批大小改由 Settings.storage_scan_batch_size 配置，默认仍为 1000。
    assert settings.storage_scan_batch_size == 1000
