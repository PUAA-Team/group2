"""Stage 57-10：作业列表按停滞筛选（57-7 延伸）。

`GET /jobs` 新增 `stalled=true/false` 查询参数，Python 侧按 stall_info
口径过滤（与 25-1 failure_type 最初的“先取候选再过滤”同一模式）：
候选只取停滞口径内的作业（训练/评估 + 运行中/准备中，57-9 口径），
stalled=true 只返回其中已停滞的，stalled=false 只返回其中未停滞的；
口径外的作业（草稿/已结束/服务等）两边都不出现；未知值 422。
"""
from test_jobs import prepare
from test_stage46_1_failed_mock_job_badge import data
from test_stage57_7_stall_alert import _seed_running_job


def _seed_set(app, workspace, payload):
    """停滞的训练、正常的训练、已结束的训练、排队中的训练各一条。"""
    stalled = _seed_running_job(app, workspace, payload, "停滞的训练", metric_minutes_ago=45)
    fresh = _seed_running_job(app, workspace, payload, "正常的训练", metric_minutes_ago=5)
    finished = _seed_running_job(app, workspace, payload, "已结束的训练",
                                 status="succeeded", metric_minutes_ago=90)
    queued = _seed_running_job(app, workspace, payload, "排队中的训练",
                               status="queued", metric_minutes_ago=90)
    return stalled, fresh, finished, queued


def _list(admin, base, **params):
    result = admin.get(base + "/jobs", params=params)
    assert result.status_code == 200, result.text
    body = result.json()
    return [row["id"] for row in body["data"]], body["pagination"]


def test_stalled_true_returns_only_stalled_running_train_jobs(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    stalled, fresh, finished, queued = _seed_set(app, workspace, payload)
    ids, pagination = _list(admin, base, kind="train", stalled="true")
    assert ids == [stalled]
    assert pagination["total"] == 1


def test_stalled_false_returns_in_scope_jobs_that_have_not_stalled(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    stalled, fresh, finished, queued = _seed_set(app, workspace, payload)
    ids, pagination = _list(admin, base, kind="train", stalled="false")
    # 口径外的已结束/排队作业不进结果，即使它们“没有停滞”。
    assert ids == [fresh]
    assert pagination["total"] == 1


def test_stalled_true_covers_evaluate_and_preparing_jobs(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    stalled_eval = _seed_running_job(app, workspace, payload, "停滞的评估",
                                     kind="evaluate", metric_minutes_ago=45)
    fresh_eval = _seed_running_job(app, workspace, payload, "正常的评估",
                                   kind="evaluate", metric_minutes_ago=5)
    preparing = _seed_running_job(app, workspace, payload, "准备中停滞的训练",
                                  status="preparing", metric_minutes_ago=None,
                                  started_minutes_ago=45)
    ids, pagination = _list(admin, base, kind="evaluate", stalled="true")
    assert ids == [stalled_eval]
    assert pagination["total"] == 1
    ids, pagination = _list(admin, base, kind="train", stalled="true")
    assert ids == [preparing]
    assert pagination["total"] == 1


def test_stalled_true_with_status_filter(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    stalled = _seed_running_job(app, workspace, payload, "运行中停滞的训练", metric_minutes_ago=45)
    preparing = _seed_running_job(app, workspace, payload, "准备中停滞的训练",
                                  status="preparing", metric_minutes_ago=None,
                                  started_minutes_ago=45)
    ids, pagination = _list(admin, base, kind="train", stalled="true", status="running")
    assert ids == [stalled]
    assert pagination["total"] == 1
    # status 与停滞口径状态无交集时直接返回空页（与 failure_type 分支同一做法）。
    ids, pagination = _list(admin, base, kind="train", stalled="true", status="draft")
    assert ids == []
    assert pagination["total"] == 0


def test_stalled_true_with_service_kind_is_empty(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    _seed_running_job(app, workspace, payload, "运行中的服务",
                      kind="service", metric_minutes_ago=90)
    ids, pagination = _list(admin, base, kind="service", stalled="true")
    assert ids == []
    assert pagination["total"] == 0


def test_stalled_unknown_value_is_422(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    assert admin.get(base + "/jobs",
                     params={"kind": "train", "stalled": "maybe"}).status_code == 422


def test_stalled_true_pagination(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    stalled_ids = {_seed_running_job(app, workspace, payload, f"停滞的训练{i}",
                                     metric_minutes_ago=45) for i in range(3)}
    _seed_running_job(app, workspace, payload, "正常的训练", metric_minutes_ago=5)
    page1, pagination = _list(admin, base, kind="train", stalled="true", page=1, page_size=2)
    assert pagination["total"] == 3
    assert len(page1) == 2
    page2, pagination = _list(admin, base, kind="train", stalled="true", page=2, page_size=2)
    assert len(page2) == 1
    assert set(page1) | set(page2) == stalled_ids
    assert not set(page1) & set(page2)


def test_stalled_true_composes_with_name_search(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    stalled, fresh, _, _ = _seed_set(app, workspace, payload)
    ids, pagination = _list(admin, base, kind="train", stalled="true", q="停滞")
    assert ids == [stalled]
    assert pagination["total"] == 1
    ids, pagination = _list(admin, base, kind="train", stalled="true", q="正常")
    assert ids == []
    assert pagination["total"] == 0
