# Stage 36-3 存储对账 skipped 暂存清单截断并返回总数（35-5 残留）：
# 进行中上传多时暂存文件可很大，skipped 清单曾全量返回；前端只用其
# 长度展示统计条与提示，不渲染清单。本轮 skipped 只保留按 storage_key
# 排序的前 100 条，另以 skipped_count 返回全量总数；干跑与确认清理
# 都经同一扫描函数返回，口径一致。
from model_platform.services.storage_reconciliation import (
    _SKIPPED_LIMIT,
    reconcile_workspace_storage,
    scan_workspace_storage,
)


def _add_staged(settings, workspace, count):
    """写入 count 个 .upload 暂存文件（零填充序号，storage_key 排序确定）。"""
    ws_dir = settings.storage_dir / workspace
    for i in range(count):
        path = ws_dir / "uploads" / f"part-{i:03d}.upload"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"u")
    return [f"{workspace}/uploads/part-{i:03d}.upload" for i in range(count)]


def _scan(app, settings, workspace, orphan_limit=100, orphan_offset=0):
    with app.state.sessions() as db:
        return scan_workspace_storage(db, settings, workspace,
                                      orphan_limit=orphan_limit, orphan_offset=orphan_offset)


def test_skipped_list_truncated_to_first_100_with_total_count(app, settings, workspace):
    keys = _add_staged(settings, workspace, 150)
    got = _scan(app, settings, workspace)
    assert _SKIPPED_LIMIT == 100
    assert len(got["skipped"]) == 100
    assert [item["storage_key"] for item in got["skipped"]] == keys[:100]
    assert got["skipped_count"] == 150
    assert all(item["reason"] == "进行中的上传暂存文件" for item in got["skipped"])


def test_skipped_below_limit_returned_in_full(app, settings, workspace):
    keys = _add_staged(settings, workspace, 2)
    got = _scan(app, settings, workspace)
    assert [item["storage_key"] for item in got["skipped"]] == keys
    assert got["skipped_count"] == 2


def test_skipped_count_same_for_dry_run_and_confirm(app, settings, workspace):
    keys = _add_staged(settings, workspace, 3)
    with app.state.sessions() as db:
        dry = reconcile_workspace_storage(db, settings, None, workspace, dry_run=True)
    assert dry["skipped_count"] == 3
    assert [item["storage_key"] for item in dry["skipped"]] == keys
    with app.state.sessions() as db:
        confirmed = reconcile_workspace_storage(db, settings, None, workspace, dry_run=False)
    assert confirmed["skipped_count"] == 3
    assert [item["storage_key"] for item in confirmed["skipped"]] == keys
    assert confirmed["deleted_count"] == 0
    assert confirmed["remaining_orphan_count"] == 0
