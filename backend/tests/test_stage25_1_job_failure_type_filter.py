"""Stage 25-1 失败原因按错误类型筛选：作业列表 failure_type 只返回该类型失败作业，
失败聚合 error_type 只返回该类型一组；未知类型 422。"""
from test_stage24_5_job_failures import data, seed_failed
from test_jobs import prepare


def test_jobs_failure_type_filter(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], [
        ("显存爆了1", "train", "failed", "CUDA out of memory", {}, 10),
        ("显存爆了2", "train", "failed", "", {"failure_code": "OUT_OF_MEMORY"}, 11),
        ("超时任务", "train", "failed", "执行超时：等待节点回包超过 600 秒", {}, 12),
        ("已完成", "train", "succeeded", None, {}, 14),
    ])
    result = admin.get(f"/api/v1/workspaces/{workspace}/jobs",
                       params={"failure_type": "out_of_memory"})
    rows = data(result)
    assert [row["name"] for row in rows] == ["显存爆了2", "显存爆了1"]  # 默认最新在前
    assert result.json()["pagination"]["total"] == 2
    # 该类型筛选只返回失败作业，已完成作业不混入
    rows = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs",
                          params={"failure_type": "timeout"}))
    assert [row["name"] for row in rows] == ["超时任务"]
    # 与 kind 筛选组合：评估类无该类型失败作业时为空
    rows = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs",
                          params={"kind": "evaluate", "failure_type": "out_of_memory"}))
    assert rows == []
    # 与非失败状态求交集为空
    result = admin.get(f"/api/v1/workspaces/{workspace}/jobs",
                       params={"failure_type": "out_of_memory", "status": "succeeded"})
    assert data(result) == []
    assert result.json()["pagination"]["total"] == 0
    # 与失败状态组合正常返回
    rows = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs",
                          params={"failure_type": "out_of_memory", "status": "failed"}))
    assert len(rows) == 2


def test_jobs_failure_type_unknown_rejected(app, admin, workspace):
    assert admin.get(f"/api/v1/workspaces/{workspace}/jobs",
                     params={"failure_type": "no_such_type"}).status_code == 422


def test_failure_summary_error_type_filter(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], [
        ("显存爆了1", "train", "failed", "CUDA out of memory", {}, 10),
        ("显存爆了2", "train", "failed", "", {"failure_code": "OUT_OF_MEMORY"}, 11),
        ("超时任务", "train", "failed", "执行超时：等待节点回包超过 600 秒", {}, 12),
    ])
    summary = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/failure-summary",
                             params={"error_type": "out_of_memory"}))
    assert summary["total_failed"] == 2
    assert [group["error_type"] for group in summary["groups"]] == ["out_of_memory"]
    assert summary["groups"][0]["count"] == 2
    # 该类型无失败作业时返回空分组，总数为 0
    summary = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/failure-summary",
                             params={"error_type": "disk_full"}))
    assert summary == {"total_failed": 0, "real_failed": 0, "groups": [], "mock_group": None}
    # 与 kind 组合过滤
    summary = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/failure-summary",
                             params={"kind": "evaluate", "error_type": "out_of_memory"}))
    assert summary == {"total_failed": 0, "real_failed": 0, "groups": [], "mock_group": None}
    # 未知类型 422
    assert admin.get(f"/api/v1/workspaces/{workspace}/jobs/failure-summary",
                     params={"error_type": "no_such_type"}).status_code == 422
