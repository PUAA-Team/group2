"""Stage 56-2 工作台总览页重做：概览新增训练作业总数/失败数与节点健康摘要。"""
from fastapi.testclient import TestClient

from conftest import create_group, create_user, login
from test_jobs import node_client, prepare, submit
from test_stage24_5_job_failures import seed_failed


def data(result, expected=200):
    assert result.status_code == expected, result.text
    return result.json()["data"]


def test_overview_counts_include_total_jobs_and_failed(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    submit(admin, base, payload)
    counts = data(admin.get(base + "/overview"))["counts"]
    assert counts["jobs"] == 1 and counts["failed"] == 0
    # 失败数走同一状态汇总：种子两条失败作业与一条已完成作业，总数与失败数一致。
    seed_failed(app, workspace, payload["model_version_id"], payload["dataset_version_id"], [
        ("失败一", "train", "failed", "CUDA out of memory", {}, 10),
        ("失败二", "train", "failed", "", {"failure_code": "OUT_OF_MEMORY"}, 11),
        ("已完成", "train", "succeeded", None, {}, 12),
    ])
    counts = data(admin.get(base + "/overview"))["counts"]
    assert counts["jobs"] == 4 and counts["failed"] == 2 and counts["succeeded"] == 1


def test_overview_nodes_summary_for_resource_readers(app, admin, workspace):
    base = f"/api/v1/workspaces/{workspace}"
    with node_client(app, admin, workspace):
        summary = data(admin.get(base + "/overview"))["nodes"]
        # 注册脚手架自带 1 个 CPU 设备与 1 个 GPU 设备，节点刚注册即在线。
        assert summary == {"nodes": {"total": 1, "online": 1},
                           "cpu": {"total": 1, "occupied": 0, "disconnected_occupied": 0},
                           "cuda": {"total": 1, "occupied": 0, "disconnected_occupied": 0}}
    assert data(admin.get(base + "/overview"))["nodes"]["nodes"] == {"total": 1, "online": 1}


def test_overview_nodes_hidden_without_resources_read(app, admin, workspace):
    group = create_group(admin, allow_actions=["training.read"])
    user = create_user(admin, group_id=group["id"])
    base = f"/api/v1/workspaces/{workspace}"
    data(admin.post(base + "/members", json={"user_id": user["id"], "role": "viewer"}))
    with TestClient(app) as member:
        login(member, "member")
        overview = member.get(base + "/overview").json()["data"]
        assert overview["nodes"] is None
        # 作业计数不受节点权限影响，仍按 training.read 口径返回。
        assert overview["counts"]["jobs"] == 0 and overview["counts"]["failed"] == 0
