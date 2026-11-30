"""Stage 46-1 失败 mock 作业详情页“演示数据”徽标：失败作业的 result 不带
mock 标记（executor 失败三路只写空 result 或 failure_stage），详情页徽标
判定走执行节点——job_view 补 is_mock：执行节点名以 mock- 开头，或该节点
任一设备型号以 mock 开头（与前端 isMockNode 同一口径）；无执行记录或
节点已删时为 False。"""
from datetime import timedelta

from sqlalchemy import select

from conftest import create_user, login  # noqa: F401  (与同目录旧测试一致)
from model_platform.compute_models import ComputeDevice, ComputeNode
from model_platform.database import new_id, utcnow
from model_platform.job_models import Execution, Job
from model_platform.models import User
from test_jobs import prepare


def data(result, expected=200):
    assert result.status_code == expected, result.text
    return result.json()["data"]


def seed_node(app, workspace, name, device_names):
    """直建节点 + 设备行，返回 node_id。"""
    with app.state.sessions() as db:
        node = ComputeNode(id=new_id("nod"), workspace_id=workspace,
                           installation_id=new_id("ins"), machine_id=new_id("mac"),
                           name=name, credential_digest=new_id("dig"))
        db.add(node)
        db.flush()
        device_ids = []
        for index, device_name in enumerate(device_names):
            device = ComputeDevice(id=new_id("dev"), node_id=node.id,
                                   hardware_id=f"hw-{index}", kind="cuda" if index == 0 else "cpu",
                                   name=device_name)
            db.add(device)
            device_ids.append(device.id)
        db.commit()
    return node.id, device_ids[0] if device_ids else None


def seed_failed_job(app, workspace, model_version_id, dataset_version_id, node_id=None, device_id=None):
    """直建失败作业；有节点时同时建一条执行记录（执行节点即判定依据）。"""
    with app.state.sessions() as db:
        actor = db.scalar(select(User).where(User.account == "owner"))
        job = Job(id=new_id("job"), workspace_id=workspace, created_by=actor.id, name="失败的演示作业",
                  kind="train", status="failed", model_version_id=model_version_id,
                  dataset_version_id=dataset_version_id, error="CUDA out of memory", result={},
                  node_id=node_id)
        db.add(job)
        db.commit()
        if node_id:
            db.add(Execution(id=new_id("exe"), job_id=job.id, node_id=node_id, device_id=device_id,
                             lease_until=utcnow() + timedelta(seconds=600),
                             started_at=utcnow() - timedelta(seconds=60),
                             finished_at=utcnow()))
            db.commit()
        return job.id


def test_job_view_is_mock_by_node_name(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    node_id, device_id = seed_node(app, workspace, "mock-演示节点", ["NVIDIA GeForce RTX 4090"])
    job_id = seed_failed_job(app, workspace, payload["model_version_id"], payload["dataset_version_id"],
                             node_id, device_id)
    detail = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/{job_id}"))
    assert detail["is_mock"] is True
    assert detail["failure"]["error_type"] == "out_of_memory"


def test_job_view_is_mock_by_mock_device(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    # 节点名未按约定写 mock-，但设备型号带 mock 前缀，同样算演示节点。
    node_id, device_id = seed_node(app, workspace, "未改名的演示节点", ["mock GeForce RTX 4090"])
    job_id = seed_failed_job(app, workspace, payload["model_version_id"], payload["dataset_version_id"],
                             node_id, device_id)
    detail = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/{job_id}"))
    assert detail["is_mock"] is True


def test_job_view_not_mock_for_real_node(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    node_id, device_id = seed_node(app, workspace, "GPU 开发机", ["NVIDIA GeForce RTX 4060"])
    job_id = seed_failed_job(app, workspace, payload["model_version_id"], payload["dataset_version_id"],
                             node_id, device_id)
    detail = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/{job_id}"))
    assert detail["is_mock"] is False


def test_job_view_not_mock_without_execution(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    # 未派发就失败的作业无执行记录、job.node_id 为空，不打演示标记。
    job_id = seed_failed_job(app, workspace, payload["model_version_id"], payload["dataset_version_id"])
    detail = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/{job_id}"))
    assert detail["is_mock"] is False


def test_job_view_is_mock_falls_back_to_job_node_id(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    # 执行记录缺失但 job.node_id 已指向 mock 节点时，仍按该节点判定。
    node_id, _device_id = seed_node(app, workspace, "mock-演示节点", ["NVIDIA GeForce RTX 4090"])
    with app.state.sessions() as db:
        actor = db.scalar(select(User).where(User.account == "owner"))
        job = Job(id=new_id("job"), workspace_id=workspace, created_by=actor.id, name="失败的演示作业",
                  kind="train", status="failed", model_version_id=payload["model_version_id"],
                  dataset_version_id=payload["dataset_version_id"], error="CUDA out of memory",
                  result={}, node_id=node_id)
        db.add(job)
        db.commit()
        job_id = job.id
    detail = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs/{job_id}"))
    assert detail["is_mock"] is True
