"""Stage 48-1 管理端资产目录作业行改走 job_summaries 批量汇总（47-4 残留）：
services/administration_queries.py 的资产目录作业行不再逐行调 job_summary
（每行取执行记录 + 节点判定），循环前用 job_summaries 一次取齐执行记录与
演示标记再逐行更新；工作空间/负责人等按行查询不动；值与单行汇总一致。"""
from conftest import create_user, login  # noqa: F401  (与同目录旧测试一致)
from test_jobs import prepare
from test_stage46_1_failed_mock_job_badge import data, seed_node
from test_stage47_4_job_summary_is_mock import seed_job


def catalog_flags(admin):
    rows = data(admin.get("/api/v1/admin/asset-catalog/jobs"))
    return {row["name"]: row["is_mock"] for row in rows}


def test_admin_catalog_job_rows_carry_is_mock(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    mock_node, mock_device = seed_node(app, workspace, "mock-演示节点", ["mock GeForce RTX 4090"])
    real_node, real_device = seed_node(app, workspace, "GPU 开发机", ["NVIDIA GeForce RTX 4060"])
    seed_job(app, workspace, payload["model_version_id"], payload["dataset_version_id"],
             "演示训练", "succeeded", {"mock": True, "accuracy": 0.9},
             mock_node, mock_device, with_execution=True)
    seed_job(app, workspace, payload["model_version_id"], payload["dataset_version_id"],
             "真实训练", "succeeded", {"accuracy": 0.8},
             real_node, real_device, with_execution=True)
    assert catalog_flags(admin) == {"演示训练": True, "真实训练": False}


def test_admin_catalog_failed_mock_job_is_mock_true(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    # 失败 mock 作业：result 恒为空，is_mock 只能走执行节点判定。
    mock_node, mock_device = seed_node(app, workspace, "mock-演示节点", ["mock GeForce RTX 4090"])
    seed_job(app, workspace, payload["model_version_id"], payload["dataset_version_id"],
             "演示失败", "failed", {},
             mock_node, mock_device, with_execution=True)
    assert catalog_flags(admin) == {"演示失败": True}
