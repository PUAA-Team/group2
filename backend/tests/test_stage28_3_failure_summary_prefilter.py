"""Stage 28-3 失败聚合与单条失败摘要预筛：26-4 只给带 error_type 的失败聚合与
作业列表加了 SQL 预筛，不带 error_type 的失败聚合与单条作业 failure_detail
仍全量扫描失败作业；本轮把 failure_code 一级预筛推广到这两条路径（无类型聚
合改按 code 分桶聚合一次取数，无码/未知码行仍走 Python 分类后合并），预筛前
后聚合与摘要结果一致。"""
from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite

from model_platform.job_models import Execution, Job
from model_platform.services.job_failures import (
    _grouped_failed_jobs_query, _iso, classify_failure,
    failure_detail, failure_summary, latest_error_line)
from test_jobs import prepare
from test_stage24_5_job_failures import data, seed_failed
from test_stage26_4_job_failure_sql_prefilter import SEED


def legacy_failure_summary(db, workspace_id, kind=None):
    """28-3 之前的全量扫描算法：加载全部失败作业再按固定口径分类分组。"""
    query = select(Job).where(Job.workspace_id == workspace_id, Job.status == "failed")
    if kind:
        query = query.where(Job.kind == kind)
    jobs = db.scalars(query.order_by(Job.created_at.asc(), Job.id.asc())).all()
    groups = {}
    for job in jobs:
        code, label = classify_failure(job)
        group = groups.setdefault(code, {"error_type": code, "error_label": label, "count": 0,
                                         "first_seen_at": None, "last_seen_at": None,
                                         "latest_job_id": None, "latest_job_name": None,
                                         "latest_error": None, "_latest_at": None})
        group["count"] += 1
        failed_at = job.created_at
        if group["first_seen_at"] is None:
            group["first_seen_at"] = _iso(failed_at)
        if group["_latest_at"] is None or failed_at >= group["_latest_at"]:
            group["_latest_at"] = failed_at
            group["last_seen_at"] = _iso(failed_at)
            group["latest_job_id"] = job.id
            group["latest_job_name"] = job.name
            group["latest_error"] = latest_error_line(job.error)
    ordered = sorted(groups.values(), key=lambda group: (-group["count"], group["last_seen_at"] or ""))
    for group in ordered:
        del group["_latest_at"]
    # 对照种子里没有 mock 作业，mock 组恒为 None（stage 45-3 同步响应形状），
    # real_failed 与 total_failed 相等（stage 47-5 同步响应形状）。
    total = sum(group["count"] for group in ordered)
    return {"total_failed": total, "real_failed": total, "groups": ordered, "mock_group": None}


def legacy_failure_detail(db, job):
    """28-3 之前的单条摘要算法：同类型首次出现全量扫描全部失败作业。"""
    code, label = classify_failure(job)
    execution = db.scalar(select(Execution).where(Execution.job_id == job.id))
    failed_at = execution.finished_at if execution and execution.finished_at else job.created_at
    same_type_first = None
    for other in db.scalars(select(Job).where(
            Job.workspace_id == job.workspace_id, Job.status == "failed")
            .order_by(Job.created_at.asc(), Job.id.asc())).all():
        if classify_failure(other)[0] == code:
            same_type_first = other.created_at
            break
    return {"error_type": code, "error_label": label, "failed_at": _iso(failed_at),
            "first_seen_at": _iso(same_type_first or failed_at),
            "latest_error": latest_error_line(job.error)}


def test_untyped_summary_matches_legacy_full_scan(app, admin, workspace):
    """无类型聚合：分桶取数 + 歧义行合并，与旧的全量扫描逐字一致。"""
    _, payload = prepare(app, admin, workspace)
    seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], SEED)
    with app.state.sessions() as db:
        assert failure_summary(db, workspace) == legacy_failure_summary(db, workspace)
        assert failure_summary(db, workspace, kind="train") == legacy_failure_summary(db, workspace, kind="train")
        assert failure_summary(db, workspace, kind="evaluate") == legacy_failure_summary(db, workspace, kind="evaluate")


def test_untyped_summary_api_groups(app, admin, workspace):
    """无类型聚合接口：已知 code 组与无码/未知码行合并进同一分组。"""
    _, payload = prepare(app, admin, workspace)
    seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], SEED)
    summary = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/failure-summary"))
    assert summary["total_failed"] == 8
    by_type = {group["error_type"]: group for group in summary["groups"]}
    # 显存不足：码 OUT_OF_MEMORY 1 条 + 纯文本 1 条 + 未知码落文本 1 条
    assert by_type["out_of_memory"]["count"] == 3
    assert by_type["out_of_memory"]["first_seen_at"].startswith("2026-11-10T10:00:00")
    assert by_type["out_of_memory"]["last_seen_at"].startswith("2026-11-13T10:00:00")
    assert by_type["out_of_memory"]["latest_job_name"] == "未知码-显存"
    assert by_type["out_of_memory"]["latest_error"] == "CUDA out of memory"
    assert by_type["runtime_error"]["count"] == 1
    assert by_type["runtime_error"]["latest_job_name"] == "码胜文本-运行"
    assert by_type["empty_error"]["count"] == 1
    assert by_type["empty_error"]["latest_error"] is None
    assert by_type["artifact_upload"]["count"] == 1
    assert by_type["storage_limit"]["count"] == 1
    assert by_type["unclassified"]["count"] == 1
    assert by_type["unclassified"]["latest_error"] == "某种没见过的报错"
    assert summary["groups"][0]["error_type"] == "out_of_memory"


def test_untyped_summary_kind_filter_matches_legacy(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], [
        ("训练-显存", "train", "failed", "CUDA out of memory", {}, 10),
        ("评估-显存", "evaluate", "failed", "CUDA out of memory", {}, 11),
        ("训练-超时", "train", "failed", "执行超时", {}, 12),
    ])
    with app.state.sessions() as db:
        for kind in (None, "train", "evaluate"):
            assert failure_summary(db, workspace, kind=kind) == legacy_failure_summary(db, workspace, kind=kind)
    summary = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/failure-summary", params={"kind": "train"}))
    assert summary["total_failed"] == 2
    assert {group["error_type"]: group["count"] for group in summary["groups"]} == {
        "out_of_memory": 1, "timeout": 1}


DETAIL_SEED = [
    ("码-存储-更早", "train", "failed", "", {"failure_code": "STORAGE_LIMIT"}, 8),
    ("文本-显存-更早", "train", "failed", "CUDA out of memory", {}, 9),
    ("码-运行-早", "train", "failed", "CUDA out of memory", {"failure_code": "RUNTIME_ERROR"}, 10),
    ("码-显存-早", "train", "failed", "", {"failure_code": "OUT_OF_MEMORY"}, 11),
    ("文本-显存-晚", "train", "failed", "CUDA out of memory", {}, 12),
]


def test_failure_detail_first_seen_matches_legacy(app, admin, workspace):
    """单条摘要：同类型首次出现加预筛后与旧的全量扫描一致；code 已映射到其他
    类型的作业被排除在候选之外，不影响首次出现时间。"""
    _, payload = prepare(app, admin, workspace)
    ids = seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], DETAIL_SEED)
    with app.state.sessions() as db:
        jobs = {job.id: job for job in db.scalars(
            select(Job).where(Job.id.in_(ids))).all()}
        for job in jobs.values():
            assert failure_detail(db, job) == legacy_failure_detail(db, job)
        # 文本-显存-晚：同类型最早是 9 日文本行，8 日存储码与 10 日运行码均不属同类
        assert failure_detail(db, jobs[ids[4]])["first_seen_at"].startswith("2026-11-09T10:00:00")
        # 码-显存-早：同类型最早同样是 9 日文本行
        assert failure_detail(db, jobs[ids[3]])["first_seen_at"].startswith("2026-11-09T10:00:00")
        # 码-运行-早：只有自己是运行异常
        assert failure_detail(db, jobs[ids[2]])["first_seen_at"].startswith("2026-11-10T10:00:00")


def test_grouped_query_loads_one_row_per_error_type(app, admin, workspace):
    """分桶查询（30-4）：按完整 SQL 分类分桶，每种错误类型只取最新一行，附带
    组内计数与首次出现时间；code/stage/文本/空错误/未分类五路口径同组合并，
    不再分已知 code 分桶与无码/未知码两路取数。"""
    _, payload = prepare(app, admin, workspace)
    seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], SEED)
    with app.state.sessions() as db:
        buckets = db.execute(_grouped_failed_jobs_query(workspace)).mappings().all()
        assert {row["error_type"]: row["type_count"] for row in buckets} == {
            "out_of_memory": 3, "runtime_error": 1, "empty_error": 1,
            "artifact_upload": 1, "storage_limit": 1, "unclassified": 1}
        assert {row["error_type"]: row["type_first"].day for row in buckets} == {
            "out_of_memory": 10, "runtime_error": 11, "empty_error": 14,
            "artifact_upload": 15, "storage_limit": 16, "unclassified": 17}
        latest = {row["error_type"]: row["name"] for row in buckets}
        assert latest["out_of_memory"] == "未知码-显存"
        assert latest["runtime_error"] == "码胜文本-运行"


def test_grouped_query_compiles_for_sqlite_and_postgresql():
    """分桶查询在 SQLite 与 PostgreSQL 方言下均可编译：窗口函数按完整分类
    CASE 表达式分桶 + JSON 取值（SQLite 为 JSON_EXTRACT，PostgreSQL 为 ->>）。"""
    for dialect in (sqlite.dialect(), postgresql.dialect()):
        sql = str(_grouped_failed_jobs_query("ws", "train").compile(dialect=dialect))
        assert "OVER" in sql and "PARTITION BY" in sql and "CASE" in sql
    sqlite_sql = str(_grouped_failed_jobs_query("ws").compile(dialect=sqlite.dialect()))
    assert "JSON_EXTRACT" in sqlite_sql
    pg_sql = str(_grouped_failed_jobs_query("ws").compile(dialect=postgresql.dialect()))
    assert "->>" in pg_sql
