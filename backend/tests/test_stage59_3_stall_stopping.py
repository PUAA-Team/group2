"""Stage 59-3：停滞口径覆盖 stopping 状态（57-10 残留）。

`stall_info` / `stall_info_map` 的状态口径由运行中/准备中扩到
运行中/准备中/正在停止：stopping 作业停在“正在停止”超过 30 分钟
同样视为停滞，进展口径与阈值与运行中/准备中完全一致（最新 metric
事件 → 执行开始时间 → 作业创建时间，30 分钟）；`GET /jobs` 的
`stalled` 筛选候选口径同步扩展（与 `status=stopping` 组合可用）；
前端横幅与 chip 文案按状态区分（见前端测试）。
"""
from test_jobs import prepare
from test_stage46_1_failed_mock_job_badge import data
from test_stage57_7_stall_alert import _seed_running_job, _stall
from test_stage57_10_stalled_filter import _list


def test_stopping_train_job_stalled_after_30_minutes_without_metric(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    job_id = _seed_running_job(app, workspace, payload, "停止中卡住的训练",
                               status="stopping", metric_minutes_ago=40)
    stall = _stall(app, admin, workspace, job_id)
    assert stall["stalled"] is True
    assert 2340 <= stall["idle_seconds"] <= 2460
    assert stall["last_progress_at"] is not None


def test_stopping_evaluate_job_not_stalled_with_recent_metric(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    job_id = _seed_running_job(app, workspace, payload, "停止中正常的评估",
                               kind="evaluate", status="stopping",
                               metric_minutes_ago=5)
    stall = _stall(app, admin, workspace, job_id)
    assert stall["stalled"] is False
    assert 240 <= stall["idle_seconds"] <= 360


def test_stopping_job_without_execution_falls_back_to_created_at_and_filter_covers_it(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    job_id = _seed_running_job(app, workspace, payload, "停止中无执行的训练",
                               status="stopping", with_execution=False,
                               created_minutes_ago=40)
    stall = _stall(app, admin, workspace, job_id)
    assert stall["stalled"] is True
    assert 2340 <= stall["idle_seconds"] <= 2460
    # stalled 筛选候选口径同步扩展：stopping 的停滞作业进结果，
    # 与 status=stopping 组合只返回它；stalled=false 时它不出现。
    ids, pagination = _list(admin, base, kind="train", stalled="true")
    assert ids == [job_id]
    assert pagination["total"] == 1
    ids, pagination = _list(admin, base, kind="train", stalled="true", status="stopping")
    assert ids == [job_id]
    assert pagination["total"] == 1
    ids, pagination = _list(admin, base, kind="train", stalled="false")
    assert ids == []
    assert pagination["total"] == 0
