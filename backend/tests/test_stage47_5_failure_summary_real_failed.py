"""Stage 47-5 failure_summary 区分真实失败数（45-3 残留）：响应新增
real_failed 字段（真实失败作业数），total_failed 仍计全部失败作业
（含 mock），口径不变；无 mock 失败作业时 real_failed 等于 total_failed。"""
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


def test_failure_summary_real_failed_counts(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    _seed(app, workspace, payload["model_version_id"], payload["dataset_version_id"])
    summary = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/failure-summary"))
    assert summary["total_failed"] == 4
    assert summary["real_failed"] == 2
    assert summary["real_failed"] == sum(g["count"] for g in summary["groups"])
    # 按类型筛选时 real_failed 同样只计该类型的真实失败作业。
    typed = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/failure-summary",
                           params={"error_type": "out_of_memory"}))
    assert typed["total_failed"] == 2
    assert typed["real_failed"] == 1


def test_failure_summary_real_failed_equals_total_without_mock(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], [
        ("真实显存爆了", "train", "failed", "CUDA out of memory", {"failure_code": "OUT_OF_MEMORY"}, 12),
        ("真实超时", "train", "failed", "执行超时", {}, 13),
    ])
    summary = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/failure-summary"))
    assert summary["total_failed"] == 2
    assert summary["real_failed"] == 2
    assert summary["mock_group"] is None
