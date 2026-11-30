# Stage 37-1 存储对账 missing 缺失记账清单截断并返回总数（36-3 残留）：
# 记账行多且磁盘文件被大量清理后缺失记账可很大，missing 清单曾全量返回；
# 前端只渲染前 20 条。本轮 missing 只保留按 storage_key 排序的前 100 条，
# 另以 missing_count 返回全量总数；干跑与确认清理都经同一扫描函数返回，
# 口径一致。
from model_platform.governance_models import StoredObject
from model_platform.services.storage_reconciliation import (
    _MISSING_LIMIT,
    reconcile_workspace_storage,
    scan_workspace_storage,
)


def _add_missing(app, workspace, count):
    """写入 count 条只有记账、磁盘无文件的 StoredObject 行（零填充序号，排序确定）。"""
    keys = []
    with app.state.sessions() as db:
        for i in range(count):
            key = f"{workspace}/artifacts/missing-{i:03d}.zip"
            row_id = f"artifact:missing-{i:03d}"
            db.add(StoredObject(id=row_id, workspace_id=workspace, owner_id=None, group_id=None,
                                kind="artifact", object_id=row_id, storage_key=key, size_bytes=4))
            keys.append(key)
        db.commit()
    return keys


def _scan(app, settings, workspace, orphan_limit=100, orphan_offset=0):
    with app.state.sessions() as db:
        return scan_workspace_storage(db, settings, workspace,
                                      orphan_limit=orphan_limit, orphan_offset=orphan_offset)


def test_missing_list_truncated_to_first_100_with_total_count(app, settings, workspace):
    keys = _add_missing(app, workspace, 150)
    got = _scan(app, settings, workspace)
    assert _MISSING_LIMIT == 100
    assert len(got["missing"]) == 100
    assert got["missing"] == keys[:100]
    assert got["missing_count"] == 150


def test_missing_below_limit_returned_in_full(app, settings, workspace):
    keys = _add_missing(app, workspace, 2)
    got = _scan(app, settings, workspace)
    assert got["missing"] == keys
    assert got["missing_count"] == 2


def test_missing_count_same_for_dry_run_and_confirm(app, settings, workspace):
    keys = _add_missing(app, workspace, 3)
    with app.state.sessions() as db:
        dry = reconcile_workspace_storage(db, settings, None, workspace, dry_run=True)
    assert dry["missing_count"] == 3
    assert dry["missing"] == keys
    with app.state.sessions() as db:
        confirmed = reconcile_workspace_storage(db, settings, None, workspace, dry_run=False)
    assert confirmed["missing_count"] == 3
    assert confirmed["missing"] == keys
    assert confirmed["deleted_count"] == 0
    assert confirmed["remaining_orphan_count"] == 0
