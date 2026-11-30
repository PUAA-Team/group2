"""Stage 30-1 失败聚合与单条失败摘要走完整 SQL 分类：29-3 只把列表 failure_type
分支改走完整 SQL 分类，聚合 error_type 分支与单条 failure_detail 仍用
failure_code 预筛 + Python 精筛；本轮把这两条路径也改走完整 SQL 分类，
与旧口径逐字一致。"""
from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite

from model_platform.job_models import Job
from model_platform.services.job_failures import (
    _group_add, _iso, _typed_failed_jobs_query, classify_failure, failure_detail,
    failure_summary, latest_error_line)
from test_jobs import prepare
from test_stage24_5_job_failures import data, seed_failed
from test_stage26_4_job_failure_sql_prefilter import SEED
from test_stage28_3_failure_summary_prefilter import DETAIL_SEED, legacy_failure_detail


def legacy_typed_summary(db, workspace_id, error_type, kind=None):
    """30-1 之前的算法：先按 failure_code 预筛候选，再逐行按固定口径精筛分组。"""
    query = select(Job).where(Job.workspace_id == workspace_id, Job.status == "failed")
    if kind:
        query = query.where(Job.kind == kind)
    jobs = db.scalars(query.order_by(Job.created_at.asc(), Job.id.asc())).all()
    groups = {}
    for job in jobs:
        code, label = classify_failure(job)
        if code != error_type:
            continue
        _group_add(groups, code, label, job.created_at, job.id, job.name, job.error)
    ordered = sorted(groups.values(), key=lambda group: (-group["count"], group["last_seen_at"] or ""))
    for group in ordered:
        del group["_first_at"]
        del group["_latest_at"]
        del group["_latest_id"]
    # 对照种子里没有 mock 作业，mock 组恒为 None（stage 45-3 同步响应形状），
    # real_failed 与 total_failed 相等（stage 47-5 同步响应形状）。
    total = sum(group["count"] for group in ordered)
    return {"total_failed": total, "real_failed": total, "groups": ordered, "mock_group": None}


EXTRA_SEED = SEED + [
    ("评估-显存", "evaluate", "failed", "CUDA out of memory", {}, 18),
    ("评估-超时", "evaluate", "failed", "执行超时", {}, 19),
]


def test_typed_summary_matches_legacy_prefilter_filter(app, admin, workspace):
    """带 error_type 的聚合：完整 SQL 分类与旧的预筛 + 精筛逐字一致；
    code/stage/文本/空错误/未分类五路口径与 kind 组合均覆盖。"""
    _, payload = prepare(app, admin, workspace)
    seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], EXTRA_SEED)
    with app.state.sessions() as db:
        for error_type in ("out_of_memory", "runtime_error", "empty_error",
                           "artifact_upload", "storage_limit", "unclassified", "timeout"):
            for kind in (None, "train", "evaluate"):
                assert failure_summary(db, workspace, kind=kind, error_type=error_type) == \
                    legacy_typed_summary(db, workspace, error_type, kind=kind)


def test_typed_summary_api_groups(app, admin, workspace):
    """带 error_type 的聚合接口：计数、首次/最近时间与最新一条作业与旧口径一致；
    无该类型失败作业时返回空分组。"""
    _, payload = prepare(app, admin, workspace)
    seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], SEED)
    summary = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/failure-summary",
                             params={"error_type": "out_of_memory"}))
    assert summary["total_failed"] == 3
    assert len(summary["groups"]) == 1
    group = summary["groups"][0]
    assert group["error_type"] == "out_of_memory"
    assert group["count"] == 3
    assert group["first_seen_at"].startswith("2026-11-10T10:00:00")
    assert group["last_seen_at"].startswith("2026-11-13T10:00:00")
    assert group["latest_job_name"] == "未知码-显存"
    assert group["latest_error"] == "CUDA out of memory"
    summary = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/failure-summary",
                             params={"error_type": "timeout"}))
    assert summary == {"total_failed": 0, "real_failed": 0, "groups": [], "mock_group": None}
    summary = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/failure-summary",
                             params={"error_type": "out_of_memory", "kind": "evaluate"}))
    assert summary == {"total_failed": 0, "real_failed": 0, "groups": [], "mock_group": None}


def test_failure_detail_first_seen_matches_legacy(app, admin, workspace):
    """单条摘要：同类型首次出现改走 SQL 的 MIN 聚合后，与旧的全量扫描逐字一致；
    code 已映射到其他类型的作业不属同类，文本/stage/空错误行同样参与比较。"""
    _, payload = prepare(app, admin, workspace)
    ids = seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], DETAIL_SEED)
    with app.state.sessions() as db:
        jobs = {job.id: job for job in db.scalars(select(Job).where(Job.id.in_(ids))).all()}
        for job in jobs.values():
            assert failure_detail(db, job) == legacy_failure_detail(db, job)


def test_typed_query_compiles_for_sqlite_and_postgresql():
    """按类型取数查询在 SQLite 与 PostgreSQL 方言下均可编译：窗口函数 + 完整
    分类 CASE 表达式（SQLite 为 JSON_EXTRACT，PostgreSQL 为 ->>）。"""
    for dialect in (sqlite.dialect(), postgresql.dialect()):
        sql = str(_typed_failed_jobs_query("ws", "out_of_memory", "train").compile(dialect=dialect))
        assert "OVER" in sql and "CASE" in sql
    sqlite_sql = str(_typed_failed_jobs_query("ws", "out_of_memory").compile(dialect=sqlite.dialect()))
    assert "JSON_EXTRACT" in sqlite_sql
    pg_sql = str(_typed_failed_jobs_query("ws", "out_of_memory").compile(dialect=postgresql.dialect()))
    assert "->>" in pg_sql
