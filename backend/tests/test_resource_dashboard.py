from contextlib import ExitStack
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import create_group, create_user, login
from model_platform.compute_models import ComputeDevice, ComputeNode
from model_platform.database import new_id, utcnow
from model_platform.job_models import Job
from test_device_purposes import data
from test_jobs import prepare
from test_mock_eight_gpu import attach_mock
from test_resource_host_summary import attach_inventory


def add_job(app, workspace, owner_id, model_version_id, name, status, *, hours_ago=1,
            mock=False, workspace_id=None):
    with app.state.sessions() as db:
        job = Job(
            id=new_id("job"), workspace_id=workspace_id or workspace, created_by=owner_id,
            name=name, kind="train", status=status, model_version_id=model_version_id,
            dataset_version_id=None, device_kind="cuda", min_memory_mb=0, node_id=None,
            priority=0, config={}, snapshot={"trainer_id": "text-classifier-v1"}, result={},
            preempted_by=None, gpu_count=1, mock=mock,
            created_at=utcnow() - timedelta(hours=hours_ago),
        )
        db.add(job)
        db.commit()
        return job.id


def test_resource_dashboard_groups_jobs_users_and_queue(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    model_version_id = payload["model_version_id"]
    owner = data(admin.get("/api/v1/auth/session"))["user"]
    users = [owner] + [create_user(admin, account=f"viewer{i}", display_name=f"成员{i}") for i in range(1, 6)]

    queued_early = add_job(app, workspace, owner["id"], model_version_id, "管理员排队", "queued", hours_ago=5)
    add_job(app, workspace, owner["id"], model_version_id, "管理员完成", "succeeded", hours_ago=4)
    add_job(app, workspace, users[1]["id"], model_version_id, "准备中", "preparing", hours_ago=3)
    add_job(app, workspace, users[1]["id"], model_version_id, "已取消", "cancelled", hours_ago=2)
    add_job(app, workspace, users[2]["id"], model_version_id, "失败", "failed", hours_ago=2)
    add_job(app, workspace, users[3]["id"], model_version_id, "已停止", "stopped", hours_ago=1)
    add_job(app, workspace, users[4]["id"], model_version_id, "服务运行中", "ready", hours_ago=1)
    queued_late = add_job(app, workspace, users[5]["id"], model_version_id, "成员排队", "queued", hours_ago=0.5)

    # 只统计提交到时间范围内的真实任务；草稿、Mock 和窗口外任务都不进入看板。
    add_job(app, workspace, owner["id"], model_version_id, "草稿", "draft", hours_ago=0.2)
    add_job(app, workspace, owner["id"], model_version_id, "模拟任务", "queued", hours_ago=0.2, mock=True)
    add_job(app, workspace, owner["id"], model_version_id, "窗口外", "succeeded", hours_ago=24 * 8)
    add_job(app, workspace, users[2]["id"], model_version_id, "两天前", "succeeded", hours_ago=48)

    one_day = data(admin.get("/api/v1/admin/resources/overview", params={"days": 1}))
    assert one_day["period"]["days"] == 1
    assert one_day["jobs"]["total"] == 8
    assert {item["key"]: item["count"] for item in one_day["jobs"]["slices"]} == {
        "succeeded": 1, "running": 2, "queued": 2, "failed": 1, "stopped": 2,
    }
    assert one_day["users"]["total_users"] == 6
    assert one_day["users"]["total_jobs"] == 8
    assert len(one_day["users"]["slices"]) == 6
    assert one_day["users"]["slices"][-1]["key"] == "other"
    assert one_day["users"]["slices"][-1]["count"] == 1

    seven_days = data(admin.get("/api/v1/admin/resources/overview", params={"days": 7}))
    assert seven_days["jobs"]["total"] == 9
    assert seven_days["jobs"]["slices"][0]["count"] == 2
    assert seven_days["queue"]["queued"] == 2
    assert seven_days["queue"]["running"] == 2
    assert seven_days["queue"]["mine"] == 1
    assert [row["id"] for row in seven_days["queue"]["jobs"]] == [queued_early, queued_late]
    assert all(row["reason"] and row["reason_code"] for row in seven_days["queue"]["jobs"])


def test_resource_dashboard_dedupes_real_gpus_and_excludes_mock(app, admin, workspace):
    with ExitStack() as stack:
        _, shared_a = attach_inventory(app, admin, workspace, stack, "共享甲", host_id="host-shared", gpu_uuid="GPU-SHARED")
        _, shared_b = attach_inventory(app, admin, workspace, stack, "共享乙", host_id="host-shared", gpu_uuid="GPU-SHARED")
        _, other = attach_inventory(app, admin, workspace, stack, "其他宿主", host_id="host-other", gpu_uuid="GPU-OTHER")
        attach_mock(app, admin, workspace, stack)

        with app.state.sessions() as db:
            other_gpu = db.scalar(select(ComputeDevice).where(
                ComputeDevice.node_id == other, ComputeDevice.kind == "cuda"))
            other_gpu.name = "RTX 4090"
            shared_gpu = db.scalar(select(ComputeDevice).where(
                ComputeDevice.node_id == shared_a, ComputeDevice.kind == "cuda"))
            shared_gpu.reserved_execution_id = "exe-dashboard-offline"
            shared_node = db.get(ComputeNode, shared_a)
            shared_node.last_seen_at = utcnow() - timedelta(minutes=10)
            db.commit()

        dashboard = data(admin.get(f"/api/v1/workspaces/{workspace}/resources/overview"))
        assert dashboard["gpu"] == {
            "total": 2, "schedulable": 1, "occupied": 0, "idle": 1, "unavailable": 1,
            "models": [
                {"model": "RTX 4060", "total": 1, "occupied": 0, "idle": 0, "unavailable": 1},
                {"model": "RTX 4090", "total": 1, "occupied": 0, "idle": 1, "unavailable": 0},
            ],
        }

        # 同一物理卡的另一条在线记录不能把已预留但失联的卡重新算成空闲。
        with app.state.sessions() as db:
            duplicate = db.scalar(select(ComputeDevice).where(
                ComputeDevice.node_id == shared_b, ComputeDevice.kind == "cuda"))
            duplicate.reserved_execution_id = "exe-dashboard-online"
            db.commit()
        occupied = data(admin.get(f"/api/v1/workspaces/{workspace}/resources/overview"))["gpu"]
        assert occupied["total"] == 2 and occupied["occupied"] == 1 and occupied["idle"] == 1
        assert occupied["unavailable"] == 0 and occupied["schedulable"] == 2


def test_resource_dashboard_scope_and_validation(app, admin, workspace):
    other = data(admin.post("/api/v1/workspaces", json={"name": "其他空间"}), 201)["id"]
    group = create_group(admin, name="资源查看组", allow_actions=["resources.read"])
    member = create_user(admin, account="resourceviewer", group_id=group["id"])
    data(admin.post(f"/api/v1/workspaces/{workspace}/members", json={"user_id": member["id"], "role": "viewer"}))

    with TestClient(app) as viewer:
        login(viewer, "resourceviewer")
        own = viewer.get(f"/api/v1/workspaces/{workspace}/resources/overview")
        assert own.status_code == 200, own.text
        assert viewer.get(f"/api/v1/workspaces/{other}/resources/overview").status_code == 404
        assert viewer.get("/api/v1/admin/resources/overview").status_code == 403

    invalid = admin.get("/api/v1/admin/resources/overview", params={"days": 2})
    assert invalid.status_code == 422 and invalid.json()["error"]["code"] == "VALIDATION_ERROR"
