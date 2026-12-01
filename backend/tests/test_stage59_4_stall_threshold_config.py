"""Stage 59-4：停滞阈值可配置（57-10 残留）。

`STALL_AFTER_SECONDS` 改走环境变量 MT_STALL_AFTER_SECONDS（默认 1800 秒）：
`stall_after_seconds()` 每次判定都重新读环境变量，`stall_info` 与
`stall_info_map` 共用该来源（后者一批只解析一次）；非法或非正值时
回落默认并记一条警告日志。阈值只影响判定，不进前端展示。
"""
import logging

from model_platform.services.job_stall import STALL_AFTER_SECONDS, stall_after_seconds
from test_jobs import prepare
from test_stage57_10_stalled_filter import _list
from test_stage57_7_stall_alert import _seed_running_job, _stall


def test_default_threshold_is_1800_seconds(app, admin, workspace, monkeypatch):
    monkeypatch.delenv("MT_STALL_AFTER_SECONDS", raising=False)
    assert stall_after_seconds() == 1800
    assert STALL_AFTER_SECONDS == 1800
    _, payload = prepare(app, admin, workspace)
    # 默认阈值 1800 秒：40 分钟（约 2400 秒）无进展视为停滞，
    # 5 分钟（约 300 秒）无进展不视为停滞。
    stalled_id = _seed_running_job(app, workspace, payload, "默认阈值停滞的训练",
                                   metric_minutes_ago=40)
    assert _stall(app, admin, workspace, stalled_id)["stalled"] is True
    fresh_id = _seed_running_job(app, workspace, payload, "默认阈值正常的训练",
                                 metric_minutes_ago=5)
    assert _stall(app, admin, workspace, fresh_id)["stalled"] is False


def test_custom_threshold_changes_judgement(app, admin, workspace, monkeypatch):
    base, payload = prepare(app, admin, workspace)
    # 阈值改 600 秒：20 分钟（约 1200 秒）无进展即停滞；详情与列表
    # 筛选（stall_info_map）口径一致。
    monkeypatch.setenv("MT_STALL_AFTER_SECONDS", "600")
    assert stall_after_seconds() == 600
    job_id = _seed_running_job(app, workspace, payload, "小阈值停滞的训练",
                               metric_minutes_ago=20)
    assert _stall(app, admin, workspace, job_id)["stalled"] is True
    ids, pagination = _list(admin, base, kind="train", stalled="true")
    assert ids == [job_id]
    assert pagination["total"] == 1
    # 阈值改 3600 秒：40 分钟（约 2400 秒）无进展也不停滞。
    monkeypatch.setenv("MT_STALL_AFTER_SECONDS", "3600")
    assert stall_after_seconds() == 3600
    assert _stall(app, admin, workspace, job_id)["stalled"] is False
    ids, pagination = _list(admin, base, kind="train", stalled="true")
    assert ids == []
    assert pagination["total"] == 0


def test_invalid_threshold_falls_back_to_default_and_logs(app, admin, workspace,
                                                         monkeypatch, caplog):
    _, payload = prepare(app, admin, workspace)
    stalled_id = _seed_running_job(app, workspace, payload, "非法阈值停滞的训练",
                                   metric_minutes_ago=40)
    fresh_id = _seed_running_job(app, workspace, payload, "非法阈值正常的训练",
                                 metric_minutes_ago=5)
    for raw in ("abc", "0", "-5"):
        monkeypatch.setenv("MT_STALL_AFTER_SECONDS", raw)
        with caplog.at_level(logging.WARNING, logger="model_platform"):
            assert stall_after_seconds() == 1800
        assert "MT_STALL_AFTER_SECONDS" in caplog.text
        # 回落默认后判定口径与默认阈值一致。
        assert _stall(app, admin, workspace, stalled_id)["stalled"] is True
        assert _stall(app, admin, workspace, fresh_id)["stalled"] is False
        caplog.clear()
