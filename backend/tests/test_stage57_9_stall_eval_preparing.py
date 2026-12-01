"""Stage 57-9：停滞提醒覆盖评估作业与准备中状态（57-7 残留）。

`stall_info` 的 kind 口径扩到训练 + 评估，状态扩到运行中 + 准备中：
进展口径仍为最新 metric 事件（与 57-2 训练曲线同一口径），准备中作业
通常还没有指标事件，以后备口径（执行开始时间 / 作业创建时间）同样判定；
服务作业、已结束作业、排队中与 stopping 作业仍无 stall。
详情页横幅文案按 kind 区分（见前端测试），列表 chip 不变。
"""
from test_jobs import prepare
from test_stage57_7_stall_alert import _seed_running_job, _stall


def test_running_evaluate_job_stalled_after_30_minutes_without_metric(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    job_id = _seed_running_job(app, workspace, payload, "停滞的评估",
                               kind="evaluate", metric_minutes_ago=40)
    stall = _stall(app, admin, workspace, job_id)
    assert stall["stalled"] is True
    assert 2340 <= stall["idle_seconds"] <= 2460
    assert stall["last_progress_at"] is not None


def test_running_evaluate_job_not_stalled_with_recent_metric(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    job_id = _seed_running_job(app, workspace, payload, "正常的评估",
                               kind="evaluate", metric_minutes_ago=5)
    stall = _stall(app, admin, workspace, job_id)
    assert stall["stalled"] is False
    assert 240 <= stall["idle_seconds"] <= 360


def test_preparing_train_job_without_metric_falls_back_to_started_at(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    job_id = _seed_running_job(app, workspace, payload, "准备中的训练",
                               status="preparing", metric_minutes_ago=None,
                               started_minutes_ago=40)
    stall = _stall(app, admin, workspace, job_id)
    assert stall["stalled"] is True
    assert 2340 <= stall["idle_seconds"] <= 2460


def test_preparing_evaluate_job_without_execution_falls_back_to_created_at(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    job_id = _seed_running_job(app, workspace, payload, "准备中的评估",
                               kind="evaluate", status="preparing",
                               with_execution=False, created_minutes_ago=40)
    stall = _stall(app, admin, workspace, job_id)
    assert stall["stalled"] is True
    assert 2340 <= stall["idle_seconds"] <= 2460


def test_preparing_job_not_stalled_when_recently_created(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    job_id = _seed_running_job(app, workspace, payload, "刚准备的训练",
                               status="preparing", with_execution=False,
                               created_minutes_ago=5)
    stall = _stall(app, admin, workspace, job_id)
    assert stall["stalled"] is False
    assert 240 <= stall["idle_seconds"] <= 360


def test_service_and_queued_jobs_have_no_stall(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    serving = _seed_running_job(app, workspace, payload, "运行中的服务",
                                kind="service", metric_minutes_ago=90)
    assert _stall(app, admin, workspace, serving) is None
    queued = _seed_running_job(app, workspace, payload, "排队中的训练",
                               status="queued", metric_minutes_ago=90)
    assert _stall(app, admin, workspace, queued) is None
    # 59-3：stopping 作业已纳入停滞口径，90 分钟无进展同样给 stall。
    stopping = _seed_running_job(app, workspace, payload, "停止中的训练",
                                 status="stopping", metric_minutes_ago=90)
    stall = _stall(app, admin, workspace, stopping)
    assert stall["stalled"] is True
    assert 5340 <= stall["idle_seconds"] <= 5460


def test_job_list_returns_stall_for_eval_and_preparing_rows(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    stalled_eval = _seed_running_job(app, workspace, payload, "列表里停滞的评估",
                                     kind="evaluate", metric_minutes_ago=45)
    fresh_eval = _seed_running_job(app, workspace, payload, "列表里正常的评估",
                                   kind="evaluate", metric_minutes_ago=5)
    preparing = _seed_running_job(app, workspace, payload, "列表里准备中的训练",
                                  status="preparing", metric_minutes_ago=None,
                                  started_minutes_ago=45)
    from test_stage46_1_failed_mock_job_badge import data
    eval_rows = {row["id"]: row for row in data(admin.get(base + "/jobs", params={"kind": "evaluate"}))}
    assert eval_rows[stalled_eval]["stall"]["stalled"] is True
    assert eval_rows[fresh_eval]["stall"]["stalled"] is False
    assert 2640 <= eval_rows[stalled_eval]["stall"]["idle_seconds"] <= 2760
    train_rows = {row["id"]: row for row in data(admin.get(base + "/jobs", params={"kind": "train"}))}
    assert train_rows[preparing]["stall"]["stalled"] is True
