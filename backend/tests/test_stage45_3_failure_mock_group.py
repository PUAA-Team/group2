"""Stage 45-3 失败聚合 mock 单独分组：failure_summary 的无类型与 error_type
分支把 mock 失败作业单独成组（mock_group），真实分组计数不含 mock 作业；
total_failed 计全部失败作业；无 mock 失败作业时 mock_group 为 None；
单条作业 failure_detail 不变；分桶查询双口径可编译。"""
from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite

from model_platform.job_models import Job
from model_platform.services.job_failures import (
    _grouped_failed_jobs_query, _typed_failed_jobs_query, failure_summary)
from test_stage24_5_job_failures import data, seed_failed
from test_jobs import prepare


def _seed(app, workspace, model_version_id, dataset_version_id):
    return seed_failed(app, workspace, model_version_id, dataset_version_id, [
        ("演示显存爆了", "train", "failed", "CUDA out of memory", {"mock": True, "failure_code": "OUT_OF_MEMORY"}, 10),
        ("演示超时", "train", "failed", "执行超时", {"mock": True}, 11),
        ("真实显存爆了", "train", "failed", "CUDA out of memory", {"failure_code": "OUT_OF_MEMORY"}, 12),
        ("真实超时", "train", "failed", "执行超时", {}, 13),
        ("真实完成", "train", "succeeded", None, {"mock": True}, 14),
    ])


def test_failure_summary_mock_group_separate(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    _seed(app, workspace, payload["model_version_id"], payload["dataset_version_id"])
    summary = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/failure-summary"))
    # total_failed 计全部失败作业，真实分组计数不含 mock 作业
    assert summary["total_failed"] == 4
    by_type = {group["error_type"]: group for group in summary["groups"]}
    assert set(by_type) == {"out_of_memory", "timeout"}
    assert by_type["out_of_memory"]["count"] == 1
    assert by_type["out_of_memory"]["latest_job_name"] == "真实显存爆了"
    assert by_type["timeout"]["count"] == 1
    assert by_type["timeout"]["latest_job_name"] == "真实超时"
    # mock 作业单独成组：两类 mock 失败各 1 条，最新一条为演示超时
    mock_group = summary["mock_group"]
    assert mock_group is not None
    assert mock_group["error_type"] == "mock"
    assert mock_group["error_label"] == "演示数据"
    assert mock_group["count"] == 2
    assert mock_group["latest_job_name"] == "演示超时"
    assert mock_group["first_seen_at"].startswith("2026-11-10")
    # 已完成 mock 作业不进失败聚合
    assert summary["total_failed"] == sum(g["count"] for g in summary["groups"]) + mock_group["count"]


def test_failure_summary_error_type_mock_split(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    _seed(app, workspace, payload["model_version_id"], payload["dataset_version_id"])
    base = f"/api/v1/workspaces/{workspace}/jobs/failure-summary"
    summary = data(admin.get(base, params={"error_type": "out_of_memory"}))
    assert summary["total_failed"] == 2
    assert [g["error_type"] for g in summary["groups"]] == ["out_of_memory"]
    assert summary["groups"][0]["count"] == 1
    assert summary["groups"][0]["latest_job_name"] == "真实显存爆了"
    assert summary["mock_group"]["count"] == 1
    assert summary["mock_group"]["latest_job_name"] == "演示显存爆了"
    # 该类型无 mock 失败作业时 mock_group 为 None
    summary = data(admin.get(base, params={"error_type": "disk_full"}))
    assert summary == {"total_failed": 0, "real_failed": 0, "groups": [], "mock_group": None}


def test_failure_summary_mock_group_queries_compile():
    for query in (_grouped_failed_jobs_query("wsp_1"),
                  _typed_failed_jobs_query("wsp_1", "out_of_memory", mock=True),
                  _typed_failed_jobs_query("wsp_1", "out_of_memory", mock=False)):
        for dialect in (sqlite.dialect(), postgresql.dialect()):
            sql = str(query.compile(dialect=dialect))
            assert "OVER" in sql
    sqlite_sql = str(_grouped_failed_jobs_query("wsp_1").compile(dialect=sqlite.dialect()))
    assert "JSON_EXTRACT" in sqlite_sql
    pg_sql = str(_grouped_failed_jobs_query("wsp_1").compile(dialect=postgresql.dialect()))
    assert "->>" in pg_sql
