# Stage 36-4：对账扫描批大小可配（35-5 残留）：
# Settings 新增 storage_scan_batch_size（环境变量 MT_STORAGE_SCAN_BATCH_SIZE，
# 默认 1000，__post_init__ 校验 1–100000，非法值启动即报错），
# scan_workspace_storage 改读该配置，模块常量 _SCAN_BATCH_SIZE 删除；
# 批大小只影响内存占用，不影响返回结果。
from dataclasses import replace

import pytest

from model_platform.config import Settings
from model_platform.governance_models import StoredObject
from model_platform.services.storage_reconciliation import scan_workspace_storage


def _setup_workspace(app, settings, workspace, count=25):
    """25 个孤儿（跨子目录）+ 1 个记账文件 + 1 条缺失记账 + 1 个暂存文件。"""
    ws_dir = settings.storage_dir / workspace
    keys = []
    for i in range(count):
        path = ws_dir / "artifacts" / f"shard-{i % 3}" / f"orphan-{i:02d}.bin"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * (i + 1))
        keys.append(f"{workspace}/artifacts/shard-{i % 3}/orphan-{i:02d}.bin")
    kept = ws_dir / "artifacts" / "kept.zip"
    kept.write_bytes(b"kept")
    staged = ws_dir / "artifacts" / "part.upload"
    staged.write_bytes(b"u")
    with app.state.sessions() as db:
        db.add(StoredObject(id="artifact:kept", workspace_id=workspace, owner_id=None,
                            group_id=None, kind="artifact", object_id="artifact:kept",
                            storage_key=f"{workspace}/artifacts/kept.zip", size_bytes=4))
        db.add(StoredObject(id="artifact:gone", workspace_id=workspace, owner_id=None,
                            group_id=None, kind="artifact", object_id="artifact:gone",
                            storage_key=f"{workspace}/artifacts/gone.zip", size_bytes=4))
        db.commit()
    return sorted(keys)


def _scan(app, scan_settings, workspace, orphan_limit=100, orphan_offset=0):
    with app.state.sessions() as db:
        return scan_workspace_storage(db, scan_settings, workspace,
                                      orphan_limit=orphan_limit, orphan_offset=orphan_offset)


def test_small_batch_size_matches_default_scan(app, settings, workspace):
    keys = _setup_workspace(app, settings, workspace)
    small = replace(settings, storage_scan_batch_size=7)
    # 批大小 7 远小于文件数，覆盖多批走访与批边界；分页取全量与分段取页
    # 的结果都应与默认批大小（1000）逐字一致。
    for limit, offset in ((100, 0), (10, 0), (10, 7), (10, 20), (100, 200)):
        got = _scan(app, small, workspace, orphan_limit=limit, orphan_offset=offset)
        want = _scan(app, settings, workspace, orphan_limit=limit, orphan_offset=offset)
        assert got == want, f"limit={limit} offset={offset} 时小批大小扫描与默认不一致"
    full = _scan(app, small, workspace, orphan_limit=None)
    assert [item["storage_key"] for item in full["orphans"]] == keys
    assert full["orphan_count"] == 25
    assert full["missing"] == [f"{workspace}/artifacts/gone.zip"]
    assert full["skipped_count"] == 1
    assert len(full["skipped"]) == 1


def test_invalid_batch_size_rejected_at_startup(tmp_path, monkeypatch):
    # 直接传参：下限与上限之外都拒绝。
    for bad in (0, -1, 100001):
        with pytest.raises(ValueError, match="MT_STORAGE_SCAN_BATCH_SIZE"):
            Settings(runtime_dir=tmp_path, storage_scan_batch_size=bad)
    # 边界值合法。
    assert Settings(runtime_dir=tmp_path, storage_scan_batch_size=1).storage_scan_batch_size == 1
    assert Settings(runtime_dir=tmp_path,
                    storage_scan_batch_size=100000).storage_scan_batch_size == 100000
    # 环境变量：非法值同样在启动（构造 Settings）时报错，非整数同样报错。
    monkeypatch.setenv("MT_STORAGE_SCAN_BATCH_SIZE", "0")
    with pytest.raises(ValueError, match="MT_STORAGE_SCAN_BATCH_SIZE"):
        Settings(runtime_dir=tmp_path)
    monkeypatch.setenv("MT_STORAGE_SCAN_BATCH_SIZE", "abc")
    with pytest.raises(ValueError):
        Settings(runtime_dir=tmp_path)


def test_default_batch_size_is_1000(tmp_path, monkeypatch):
    assert Settings(runtime_dir=tmp_path).storage_scan_batch_size == 1000
    monkeypatch.setenv("MT_STORAGE_SCAN_BATCH_SIZE", "50")
    assert Settings(runtime_dir=tmp_path).storage_scan_batch_size == 50
