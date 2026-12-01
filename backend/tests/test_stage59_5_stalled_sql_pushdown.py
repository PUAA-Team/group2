"""Stage 59-5：stalled 筛选 SQL 下推（57-10 残留，类比 29-3）。

`GET /jobs` 的 `stalled` 分支改走 SQL 分类表达式（进展时刻取最新 metric
事件 / 执行开始时间 / 作业创建时间三者之首个非空值，与 Python 侧 stall_info
同口径；阈值走 59-4 的配置值），计数与分页在数据库里完成，不再 Python 侧
先取全部候选再过滤；`stall_info_map` 的列表批量口径不变（仍用于 chip/横幅
展示）。SQL 与 Python 判定逐一对照，边界 1 秒内的截断差异测试避开。
"""
from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite

from model_platform.job_models import Job
from model_platform.services.job_stall import STALLED_KINDS, STALLED_STATUSES, stalled_sql
from test_jobs import prepare
from test_stage24_5_job_failures import seed_failed
from test_stage57_10_stalled_filter import _list
from test_stage57_7_stall_alert import _seed_running_job, _stall


def _seed_set(app, workspace, payload):
    """覆盖三路进展口径（指标事件/开始时间/创建时间）与三种口径内状态
    （运行中/准备中/正在停止），另加三类口径外作业。返回
    (python_stalled, python_fresh, out_of_scope)。"""
    stalled = _seed_running_job(app, workspace, payload, "停滞的训练", metric_minutes_ago=45)
    fresh = _seed_running_job(app, workspace, payload, "正常的训练", metric_minutes_ago=5)
    started_stalled = _seed_running_job(app, workspace, payload, "无指标停滞的训练",
                                        metric_minutes_ago=None, started_minutes_ago=45)
    started_fresh = _seed_running_job(app, workspace, payload, "无指标正常的训练",
                                      metric_minutes_ago=None, started_minutes_ago=5)
    created_stalled = _seed_running_job(app, workspace, payload, "无执行停滞的训练",
                                        with_execution=False, created_minutes_ago=45)
    created_fresh = _seed_running_job(app, workspace, payload, "无执行正常的训练",
                                      with_execution=False, created_minutes_ago=5)
    eval_stalled = _seed_running_job(app, workspace, payload, "停滞的评估",
                                     kind="evaluate", metric_minutes_ago=45)
    preparing = _seed_running_job(app, workspace, payload, "准备中停滞的训练",
                                  status="preparing", metric_minutes_ago=None,
                                  started_minutes_ago=45)
    stopping = _seed_running_job(app, workspace, payload, "正在停止停滞的训练",
                                 status="stopping", metric_minutes_ago=45)
    finished = _seed_running_job(app, workspace, payload, "已结束的训练",
                                 status="succeeded", metric_minutes_ago=90)
    queued = _seed_running_job(app, workspace, payload, "排队中的训练",
                               status="queued", metric_minutes_ago=90)
    serving = _seed_running_job(app, workspace, payload, "运行中的服务",
                                kind="service", metric_minutes_ago=90)
    return ({stalled, started_stalled, created_stalled, eval_stalled, preparing, stopping},
            {fresh, started_fresh, created_fresh},
            {finished, queued, serving})


def test_stalled_sql_matches_python_judgement(app, admin, workspace, monkeypatch):
    """直接对 SQL 表达式断言：SQL 判停滞/未停滞的作业集合与 Python 侧
    stall_info 逐条判定的结果一致，口径外作业两边都不出现；表达式在
    SQLite 与 PostgreSQL 方言下均可编译。"""
    monkeypatch.delenv("MT_STALL_AFTER_SECONDS", raising=False)
    base, payload = prepare(app, admin, workspace)
    py_stalled, py_fresh, out_of_scope = _seed_set(app, workspace, payload)
    for job_id in py_stalled:
        assert _stall(app, admin, workspace, job_id)["stalled"] is True
    for job_id in py_fresh:
        assert _stall(app, admin, workspace, job_id)["stalled"] is False
    for job_id in out_of_scope:
        assert _stall(app, admin, workspace, job_id) is None
    with app.state.sessions() as db:
        sql_stalled = {job.id for job in db.scalars(select(Job).where(
            Job.workspace_id == workspace, Job.kind.in_(STALLED_KINDS),
            Job.status.in_(STALLED_STATUSES), stalled_sql())).all()}
        sql_fresh = {job.id for job in db.scalars(select(Job).where(
            Job.workspace_id == workspace, Job.kind.in_(STALLED_KINDS),
            Job.status.in_(STALLED_STATUSES), ~stalled_sql())).all()}
    assert sql_stalled == py_stalled
    assert sql_fresh == py_fresh
    assert not sql_stalled & sql_fresh
    assert not sql_stalled & out_of_scope and not sql_fresh & out_of_scope
    # 59-4 的配置阈值同样走 SQL：20 分钟无进展在默认阈值下不停滞，
    # 阈值改 600 秒后即停滞；5 分钟无进展的作业在 600 秒阈值下仍不停滞。
    mid = _seed_running_job(app, workspace, payload, "20分钟前指标的训练",
                            metric_minutes_ago=20)
    assert _stall(app, admin, workspace, mid)["stalled"] is False
    monkeypatch.setenv("MT_STALL_AFTER_SECONDS", "600")
    with app.state.sessions() as db:
        sql_stalled = {job.id for job in db.scalars(select(Job).where(
            Job.workspace_id == workspace, Job.kind.in_(STALLED_KINDS),
            Job.status.in_(STALLED_STATUSES), stalled_sql())).all()}
    assert sql_stalled == py_stalled | {mid}
    query = select(Job).where(stalled_sql())
    for dialect in (sqlite.dialect(), postgresql.dialect()):
        sql = str(query.compile(dialect=dialect))
        assert "coalesce" in sql.lower() and "execution_events" in sql


def test_stalled_sql_pagination_total_and_order(app, admin, workspace, monkeypatch):
    """计数与分页在数据库里完成：total 为停滞作业总数，两页不重不漏；
    newest/oldest 顺序与 Python 侧旧分支一致（created_at + id）。"""
    monkeypatch.delenv("MT_STALL_AFTER_SECONDS", raising=False)
    base, payload = prepare(app, admin, workspace)
    oldest = _seed_running_job(app, workspace, payload, "停滞A", metric_minutes_ago=45,
                               created_minutes_ago=63)
    middle = _seed_running_job(app, workspace, payload, "停滞B", metric_minutes_ago=45,
                               created_minutes_ago=62)
    newest = _seed_running_job(app, workspace, payload, "停滞C", metric_minutes_ago=45,
                               created_minutes_ago=61)
    _seed_running_job(app, workspace, payload, "正常的训练", metric_minutes_ago=5)
    page1, pagination = _list(admin, base, kind="train", stalled="true", page=1, page_size=2)
    assert pagination["total"] == 3
    assert page1 == [newest, middle]
    page2, pagination = _list(admin, base, kind="train", stalled="true", page=2, page_size=2)
    assert page2 == [oldest]
    assert set(page1) | set(page2) == {oldest, middle, newest}
    assert not set(page1) & set(page2)
    ids, pagination = _list(admin, base, kind="train", stalled="true",
                            page=1, page_size=2, sort="oldest")
    assert ids == [oldest, middle]
    assert pagination["total"] == 3


def test_stalled_sql_composes_with_status_and_failure_type(app, admin, workspace, monkeypatch):
    """与 status 组合：只返回口径内指定状态的停滞作业，无交集时空页；
    与 failure_type 同时传时 failure_type 分支先行（57-10 同一做法）。"""
    monkeypatch.delenv("MT_STALL_AFTER_SECONDS", raising=False)
    base, payload = prepare(app, admin, workspace)
    stalled = _seed_running_job(app, workspace, payload, "运行中停滞的训练", metric_minutes_ago=45)
    preparing = _seed_running_job(app, workspace, payload, "准备中停滞的训练",
                                  status="preparing", metric_minutes_ago=None,
                                  started_minutes_ago=45)
    failed_id = seed_failed(app, workspace, payload["model_version_id"],
                            payload["dataset_version_id"],
                            [("显存不足的失败", "train", "failed", "CUDA out of memory",
                              {"failure_code": "OUT_OF_MEMORY"}, 10)])[0]
    ids, pagination = _list(admin, base, kind="train", stalled="true", status="running")
    assert ids == [stalled]
    assert pagination["total"] == 1
    ids, pagination = _list(admin, base, kind="train", stalled="true", status="draft")
    assert ids == []
    assert pagination["total"] == 0
    ids, pagination = _list(admin, base, kind="train", stalled="true", status="failed")
    assert ids == []
    assert pagination["total"] == 0
    # failure_type 分支先行：返回失败原因匹配的作业，不受 stalled 影响。
    ids, pagination = _list(admin, base, kind="train", stalled="true",
                            failure_type="out_of_memory")
    assert ids == [failed_id]
    assert pagination["total"] == 1
