"""Stage 60-1：停滞判定三路口径统一走 SQL（59-5 残留）。

列表批量 stall_info_map 与单行 stall_info 改走一次 SQL 查询取齐
(last_progress_sql(), stalled_sql())，stalled 标志以 SQL 为准，与 GET /jobs
的 stalled 筛选同一表达式，收口 59-5 残留的阈值边界 1 秒差异；idle_seconds
仍在 Python 侧由同一进展时刻算，只影响“约 X 分钟”文案。
"""
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite

from model_platform.database import aware, utcnow
from model_platform.job_models import Execution, ExecutionEvent, Job
from model_platform.services.job_stall import (
    last_progress_sql, stall_info, stall_info_map, stalled_sql,
)
from test_jobs import prepare
from test_stage57_10_stalled_filter import _list
from test_stage57_7_stall_alert import _seed_running_job, _stall
from test_stage59_5_stalled_sql_pushdown import _seed_set


def _rows(admin, base, **params):
    result = admin.get(base + "/jobs", params={"kind": "train", "page_size": 50, **params})
    assert result.status_code == 200, result.text
    return {row["id"]: row for row in result.json()["data"]}


def test_stall_map_single_and_filter_agree(app, admin, workspace, monkeypatch):
    """列表 chip（stall_info_map）、详情横幅（stall_info 单行）与 stalled
    筛选三路的 stalled 标志一致：停滞作业三路都判停滞、正常作业三路都不
    停滞、口径外作业三路都为 None；单行与列表的进展时刻与 idle 秒数一致。"""
    monkeypatch.delenv("MT_STALL_AFTER_SECONDS", raising=False)
    base, payload = prepare(app, admin, workspace)
    py_stalled, py_fresh, out_of_scope = _seed_set(app, workspace, payload)
    rows = {}
    for kind in ("train", "evaluate", "service"):
        rows.update(_rows(admin, base, kind=kind))
    for job_id in py_stalled:
        assert rows[job_id]["stall"]["stalled"] is True
    for job_id in py_fresh:
        assert rows[job_id]["stall"]["stalled"] is False
    for job_id in out_of_scope:
        assert rows[job_id]["stall"] is None
    # 详情单行与列表批量：同一作业的 stalled 与进展时刻一致，idle 秒数
    # 只差两次调用之间的时钟推进（放宽到 2 秒）。
    for job_id in py_stalled | py_fresh:
        detail = _stall(app, admin, workspace, job_id)
        listed = rows[job_id]["stall"]
        assert detail["stalled"] == listed["stalled"]
        assert detail["last_progress_at"] == listed["last_progress_at"]
        assert abs(detail["idle_seconds"] - listed["idle_seconds"]) <= 2
    # 筛选与列表 chip 一致：stalled=true/false 各自恰好是 chip 为真/假的行。
    for kind in ("train", "evaluate", "service"):
        kind_rows = _rows(admin, base, kind=kind)
        stalled_ids, _ = _list(admin, base, kind=kind, stalled="true", page_size=50)
        assert set(stalled_ids) == {job_id for job_id, row in kind_rows.items()
                                    if row["stall"] and row["stall"]["stalled"] is True}
        fresh_ids, _ = _list(admin, base, kind=kind, stalled="false", page_size=50)
        assert set(fresh_ids) == {job_id for job_id, row in kind_rows.items()
                                  if row["stall"] and row["stall"]["stalled"] is False}


def test_stall_boundary_sql_wins_over_python_truncation(app, admin, workspace, monkeypatch):
    """边界收口：进展时刻恰为阈值 + 0.5 秒前时，旧 Python 口径 int() 截断
    会把 idle 算成 1800 秒、判未停滞，SQL 直接比较时刻判停滞；60-1 起
    stalled 标志一律以 SQL 为准。冻结 now 做确定性断言，不依赖真实耗时。"""
    monkeypatch.delenv("MT_STALL_AFTER_SECONDS", raising=False)
    base, payload = prepare(app, admin, workspace)
    job_id = _seed_running_job(app, workspace, payload, "边界作业", metric_minutes_ago=45)
    with app.state.sessions() as db:
        event_created = db.scalar(select(ExecutionEvent.created_at).join(
            Execution, Execution.id == ExecutionEvent.execution_id).where(
            Execution.job_id == job_id, ExecutionEvent.type == "metric"))
        job = db.get(Job, job_id)
        # 冻结在进展时刻 + 1800.5 秒：SQL 判停滞，旧 Python int() 截断判未停滞。
        moment = aware(event_created) + timedelta(seconds=1800.5)
        assert int((aware(moment) - aware(event_created)).total_seconds()) == 1800
        assert stall_info(db, job, now=moment)["stalled"] is True
        assert stall_info_map(db, [job], now=moment)[job_id]["stalled"] is True
        assert db.scalar(select(stalled_sql(now=moment)).where(Job.id == job_id)) is True
        # 阈值内侧同样一致：进展时刻 + 1799.5 秒时两路都判未停滞。
        early = aware(event_created) + timedelta(seconds=1799.5)
        assert stall_info(db, job, now=early)["stalled"] is False
        assert db.scalar(select(stalled_sql(now=early)).where(Job.id == job_id)) is False


def test_stall_rows_query_compiles_both_dialects():
    """批量查询（id + 进展时刻 + 停滞标志）在 SQLite 与 PostgreSQL 两种
    方言下均可编译，且含 coalesce 与 execution_events 子查询。"""
    query = select(Job.id, last_progress_sql(), stalled_sql()).where(Job.id.in_(["job-x"]))
    for dialect in (sqlite.dialect(), postgresql.dialect()):
        sql = str(query.compile(dialect=dialect))
        assert "coalesce" in sql.lower() and "execution_events" in sql
