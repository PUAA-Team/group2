"""Stage 47-4 作业列表行失败 mock 作业徽标口径统一（46-3 残留）：job_summary
增加 is_mock（复用 46-1 的 job_is_mock 节点判定口径，执行节点取
execution.node_id、缺失时回落 job.node_id）；列表查询走 job_summaries
批量取执行记录与演示标记，避免每行多查；失败 mock 作业（result 恒为
空）也能在列表行打上徽标。"""
from datetime import timedelta

from sqlalchemy import select

from conftest import create_user, login  # noqa: F401  (与同目录旧测试一致)
from model_platform.database import new_id, utcnow
from model_platform.job_models import Execution, Job
from model_platform.models import User
from test_jobs import prepare
from test_stage46_1_failed_mock_job_badge import data, seed_node


def seed_job(app, workspace, model_version_id, dataset_version_id, name, status, result,
             node_id=None, device_id=None, with_execution=False):
    """直建作业；有节点且 with_execution 时同时建一条执行记录。"""
    with app.state.sessions() as db:
        actor = db.scalar(select(User).where(User.account == "owner"))
        job = Job(id=new_id("job"), workspace_id=workspace, created_by=actor.id, name=name,
                  kind="train", status=status, model_version_id=model_version_id,
                  dataset_version_id=dataset_version_id,
                  error="CUDA out of memory" if status == "failed" else None,
                  result=result, node_id=node_id)
        db.add(job)
        db.commit()
        if with_execution and node_id:
            db.add(Execution(id=new_id("exe"), job_id=job.id, node_id=node_id, device_id=device_id,
                             lease_until=utcnow() + timedelta(seconds=600),
                             started_at=utcnow() - timedelta(seconds=60),
                             finished_at=utcnow()))
            db.commit()
        return job.id


def list_flags(admin, workspace):
    rows = data(admin.get(f"/api/v1/workspaces/{workspace}/jobs"))
    return {row["name"]: row["is_mock"] for row in rows}


def test_job_summary_list_carries_is_mock(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    mock_node, mock_device = seed_node(app, workspace, "mock-演示节点", ["mock GeForce RTX 4090"])
    real_node, real_device = seed_node(app, workspace, "GPU 开发机", ["NVIDIA GeForce RTX 4060"])
    # 成功 mock 作业：result 带 mock 标记，is_mock 同样为真。
    seed_job(app, workspace, payload["model_version_id"], payload["dataset_version_id"],
             "演示训练", "succeeded", {"mock": True, "accuracy": 0.9},
             mock_node, mock_device, with_execution=True)
    # 失败 mock 作业：result 恒为空，is_mock 只能走执行节点判定。
    seed_job(app, workspace, payload["model_version_id"], payload["dataset_version_id"],
             "演示失败", "failed", {},
             mock_node, mock_device, with_execution=True)
    # 真实作业：result 无标记、节点为真机。
    seed_job(app, workspace, payload["model_version_id"], payload["dataset_version_id"],
             "真实训练", "succeeded", {"accuracy": 0.8},
             real_node, real_device, with_execution=True)
    flags = list_flags(admin, workspace)
    assert flags == {"演示训练": True, "演示失败": True, "真实训练": False}


def test_job_summary_failed_mock_job_is_mock_true_via_node_fallback(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    # 执行记录缺失但 job.node_id 指向 mock 节点时，列表行仍按该节点判定。
    mock_node, _device = seed_node(app, workspace, "mock-演示节点", ["mock GeForce RTX 4090"])
    seed_job(app, workspace, payload["model_version_id"], payload["dataset_version_id"],
             "演示失败", "failed", {}, mock_node, with_execution=False)
    # 节点名未按约定、但设备型号带 mock 前缀，同样算演示节点。
    unnamed_node, unnamed_device = seed_node(app, workspace, "未改名的演示节点", ["mock GeForce RTX 4090"])
    seed_job(app, workspace, payload["model_version_id"], payload["dataset_version_id"],
             "演示失败二", "failed", {}, unnamed_node, unnamed_device, with_execution=True)
    flags = list_flags(admin, workspace)
    assert flags == {"演示失败": True, "演示失败二": True}


def test_job_summary_real_job_is_mock_false(app, admin, workspace):
    _, payload = prepare(app, admin, workspace)
    real_node, real_device = seed_node(app, workspace, "GPU 开发机", ["NVIDIA GeForce RTX 4060"])
    seed_job(app, workspace, payload["model_version_id"], payload["dataset_version_id"],
             "真实训练", "succeeded", {"accuracy": 0.8},
             real_node, real_device, with_execution=True)
    # 未派发就失败的作业：无执行记录、job.node_id 为空，不打演示标记。
    seed_job(app, workspace, payload["model_version_id"], payload["dataset_version_id"],
             "未派发失败", "failed", {})
    flags = list_flags(admin, workspace)
    assert flags == {"真实训练": False, "未派发失败": False}
