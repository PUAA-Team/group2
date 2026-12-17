from contextlib import ExitStack
import secrets
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from model_platform.compute_models import ComputeDevice
from test_compute import enrollment, registration
from test_device_purposes import attach, claim, data
from test_jobs import prepare, submit


def attach_mock(app, admin, workspace, stack, name="Mock八卡节点"):
    _, code = enrollment(admin, workspace, name=name)
    key = secrets.token_urlsafe(32)
    payload = registration(code, key, installation_id=str(uuid4()), machine_id=secrets.token_hex(32))
    inventory = payload["inventory"]
    inventory["is_mock"] = True
    inventory["runtime"]["trainers"] = ["text-classifier-v1"]
    inventory["devices"] = [inventory["devices"][0]] + [
        {"uuid": f"mock-gpu-{index}", "kind": "cuda", "name": f"Mock GPU {index}", "memory_mb": 8192,
         "utilization": 0, "used_memory_mb": 0, "driver": "mock"}
        for index in range(8)
    ]
    worker = stack.enter_context(TestClient(app))
    node = data(worker.post("/api/worker/v1/register", json=payload))["node_id"]
    worker.headers["Authorization"] = "Bearer " + key
    return worker, node


def test_mock_eight_gpu_group_reservation_release_and_channel_isolation(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    with ExitStack() as stack:
        mock_worker, mock_node = attach_mock(app, admin, workspace, stack)
        real_worker, _, _ = attach(app, admin, workspace, stack, "真实隔离节点")
        mock_job = submit(admin, base, {
            **payload, "name": "Mock八卡训练", "device_kind": "cuda", "gpu_count": 8, "mock": True,
        })
        real_job = submit(admin, base, {**payload, "name": "真实普通训练", "device_kind": "cpu"})

        # Mock 节点只领取 Mock 任务；真实节点只领取真实任务。
        mock_lease = claim(mock_worker)
        assert mock_lease is not None and mock_lease["job_id"] == mock_job["id"]
        assert len(mock_lease["devices"]) == 8
        real_lease = claim(real_worker)
        assert real_lease is not None and real_lease["job_id"] == real_job["id"]
        with app.state.sessions() as db:
            reserved = db.scalar(select(func.count()).select_from(ComputeDevice).where(
                ComputeDevice.reserved_execution_id.startswith(mock_lease["execution_id"])))
            assert reserved == 8

        summary = admin.get(f"/api/v1/workspaces/{workspace}/resources", params={"include_summary": "true"}).json()["summary"]
        assert summary["nodes"]["total"] == 1  # Mock 节点不计入真实资源汇总
        assert summary["cuda"]["total"] == 0

        # 模拟任务可以按模拟通道结束并释放全部 8 张预留卡。
        finished = data(mock_worker.post(f"/api/worker/v1/executions/{mock_lease['execution_id']}/finish",
                                         json={"status": "failed", "error": "模拟执行结束"}))
        assert finished["status"] == "failed"
        with app.state.sessions() as db:
            remaining = db.scalar(select(func.count()).select_from(ComputeDevice).where(
                ComputeDevice.reserved_execution_id.startswith(mock_lease["execution_id"])))
            assert remaining == 0

        # 释放真实节点后，仅有 Mock 排队任务时真实 Worker 仍不能领取模拟任务。
        data(real_worker.post(f"/api/worker/v1/executions/{real_lease['execution_id']}/finish",
                              json={"status": "failed", "error": "真实任务结束"}))
        second_mock = submit(admin, base, {
            **payload, "name": "Mock八卡训练二", "device_kind": "cuda", "gpu_count": 8, "mock": True,
        })
        assert claim(real_worker) is None
        assert claim(mock_worker)["job_id"] == second_mock["id"]


def test_real_multi_gpu_request_rejected_until_mock_flag(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    result = admin.post(base + "/jobs", json={**payload, "device_kind": "cuda", "gpu_count": 2, "mock": False})
    assert result.status_code == 422
    assert result.json()["error"]["code"] == "MULTI_GPU_UNSUPPORTED"
