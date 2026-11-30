"""Stage 30-4 无类型失败聚合统一改走完整 SQL 分类：28-3 的无类型聚合分两路
取数（已知 code 分桶聚合 + 无码/未知码行 Python 分类合并），本轮改为按完整
SQL 分类表达式分桶的窗口查询一次取数，每组只取最新一行，附带组内计数与首次
出现时间；_known_code_latest_query 与 _ambiguous_failed_jobs_query 随之删除，
28-3 旧测试里直接覆盖两者的用例改为覆盖新分桶查询，legacy 全量扫描对照保留。"""
from sqlalchemy import select

from model_platform.job_models import Job
from model_platform.services.job_failures import (
    _grouped_failed_jobs_query, classify_failure, failure_summary)
from test_jobs import prepare
from test_stage24_5_job_failures import data, seed_failed
from test_stage26_4_job_failure_sql_prefilter import SEED
from test_stage28_3_failure_summary_prefilter import legacy_failure_summary
from test_stage30_1_failure_summary_sql import EXTRA_SEED


def test_untyped_summary_matches_legacy_full_scan(app, admin, workspace):
    """无类型聚合：完整 SQL 分类分桶一次取数，与旧的全量扫描逐字一致；
    code/stage/文本/空错误/未分类五路口径与 kind 组合均覆盖。"""
    _, payload = prepare(app, admin, workspace)
    seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], EXTRA_SEED)
    with app.state.sessions() as db:
        for kind in (None, "train", "evaluate"):
            assert failure_summary(db, workspace, kind=kind) == \
                legacy_failure_summary(db, workspace, kind=kind)


def test_untyped_summary_api_kind_filter(app, admin, workspace):
    """无类型聚合接口：kind 过滤后分组计数与旧口径一致；无该类型失败作业的
    空间返回空分组。"""
    _, payload = prepare(app, admin, workspace)
    seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], EXTRA_SEED)
    summary = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/failure-summary",
                             params={"kind": "evaluate"}))
    assert summary["total_failed"] == 2
    assert {group["error_type"]: group["count"] for group in summary["groups"]} == {
        "out_of_memory": 1, "timeout": 1}
    by_type = {group["error_type"]: group for group in summary["groups"]}
    assert by_type["out_of_memory"]["latest_job_name"] == "评估-显存"
    assert by_type["timeout"]["latest_job_name"] == "评估-超时"
    summary = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/failure-summary",
                             params={"kind": "service"}))
    assert summary == {"total_failed": 0, "real_failed": 0, "groups": [], "mock_group": None}


def test_grouped_query_counts_match_python_classification(app, admin, workspace):
    """分桶查询的组内计数与 Python 侧逐行分类的计数逐一对照：SQL 分类口径与
    Python 口径一致，分桶没有漏行也没有把一行算进两组。"""
    _, payload = prepare(app, admin, workspace)
    seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], EXTRA_SEED)
    with app.state.sessions() as db:
        expected = {}
        for job in db.scalars(select(Job).where(
                Job.workspace_id == workspace, Job.status == "failed")).all():
            code, _ = classify_failure(job)
            expected[code] = expected.get(code, 0) + 1
        buckets = db.execute(_grouped_failed_jobs_query(workspace)).mappings().all()
        assert {row["error_type"]: row["type_count"] for row in buckets} == expected
        assert sum(row["type_count"] for row in buckets) == 10
        # 每组只取最新一行：最新行是该组 (created_at, id) 最大者。
        latest = {row["error_type"]: row["name"] for row in buckets}
        assert latest["out_of_memory"] == "评估-显存"
        assert latest["timeout"] == "评估-超时"
