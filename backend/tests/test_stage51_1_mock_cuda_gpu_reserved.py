"""Stage 51-1：mock cuda 作业不计入 GPU 预留时长（50-1 残留）。

50-1 放行后，mock 节点可以认领显式指定到本节点的 cuda 作业并跑满时长；
resource_totals 的 GPU 预留时长只按 Job.device_kind == 'cuda' 累加、不认
mock，mock cuda 作业的执行时长会被误计入，与 42-5“mock 任务不计入 GPU
预留时长”的口径（当时只钉住 CPU 作业）不一致。本轮在累加时排除 mock
节点上的执行（46-1 job_is_mock 口径，job_mock_flags 批量判定，不逐行多查）。
"""
import secrets
from contextlib import ExitStack
from datetime import timedelta
from uuid import uuid4

from fastapi.testclient import TestClient

from model_platform.database import utcnow
from model_platform.job_models import Execution
from test_compute import enrollment, registration
from test_device_purposes import claim, data
from test_jobs import fake_artifact, prepare, submit


def attach_node(app, admin, workspace, stack, name, *, mock=False, cuda_available=False):
    """接入一个节点：mock 节点带一块型号以 mock 开头的 cuda 设备（42-1 的
    mock GeForce RTX 4090），真实节点带一块普通 cuda 设备；清单必须恰含一个
    CPU 设备。真实节点要认领 cuda 作业需 runtime.cuda_available 为真。"""
    _, code = enrollment(admin, workspace, name=name)
    key = secrets.token_urlsafe(32)
    payload = registration(code, key, installation_id=str(uuid4()), machine_id=secrets.token_hex(32))
    payload["inventory"]["runtime"] = {
        **payload["inventory"]["runtime"], "cuda_available": cuda_available,
        "trainers": ["text-classifier-v1", "image-classifier-v1", "qwen-lora-v1"]}
    cpu = {"uuid": "cpu-test", "kind": "cpu", "name": "CPU", "memory_mb": 16000}
    gpu = {"uuid": "mock-gpu-0000" if mock else "GPU-test", "kind": "cuda",
           "name": "mock GeForce RTX 4090" if mock else "RTX test",
           "memory_mb": 24576 if mock else 8000, "utilization": 5,
           "used_memory_mb": 1024, "driver": "mock-550.54" if mock else "test"}
    payload["inventory"]["devices"] = [cpu, gpu]
    worker = stack.enter_context(TestClient(app))
    node = data(worker.post("/api/worker/v1/register", json=payload))["node_id"]
    worker.headers["Authorization"] = "Bearer " + key
    return worker, node


def _stats(admin):
    result = admin.get("/api/v1/admin/statistics")
    assert result.status_code == 200, result.text
    return result.json()["data"]["resources"]


def _run_cuda_job(app, admin, workspace, worker, node, *, mock_result):
    """在指定节点上跑满一个 cuda 作业：认领、started 事件、开始时间拨回 600 秒
    前、成功结束；返回本次统计前的 GPU 预留时长增量。"""
    base, payload = prepare(app, admin, workspace)
    before = _stats(admin)["gpu_reserved_seconds"]
    job = submit(admin, base, {**payload, "device_kind": "cuda", "node_id": node})
    lease = claim(worker)
    assert lease is not None and lease["job_id"] == job["id"], lease
    assert lease["device"]["kind"] == "cuda"
    execution_id = lease["execution_id"]
    assert worker.post(f"/api/worker/v1/executions/{execution_id}/events",
                       json={"seq": 1, "type": "started", "payload": {}}).status_code == 200
    result = {"mock": True, "accuracy": 0.9} if mock_result else {"accuracy": 0.9}
    # 成功训练需先回传模型产物（42-5 同一流程）。
    artifact = fake_artifact()
    assert worker.post(f"/api/worker/v1/executions/{execution_id}/artifact",
                       files={"file": ("artifact.zip", artifact)}).status_code == 200
    assert worker.post(f"/api/worker/v1/executions/{execution_id}/finish",
                       json={"status": "succeeded", "result": result}).status_code == 200
    with app.state.sessions() as db:
        execution = db.get(Execution, execution_id)
        # 开始时间拨回 600 秒前：若被误算进 GPU 预留时长，这里会多出约 600 秒。
        execution.started_at = utcnow() - timedelta(seconds=600)
        db.commit()
    return _stats(admin)["gpu_reserved_seconds"] - before


def test_mock_cuda_execution_excluded_from_gpu_reserved_time(app, admin, workspace):
    """mock cuda 作业跑满 600 秒，GPU 预留时长仍计 0（42-5 口径的 cuda 延伸）。"""
    with ExitStack() as stack:
        worker, node = attach_node(app, admin, workspace, stack, "mock-演示节点", mock=True)
        assert _run_cuda_job(app, admin, workspace, worker, node, mock_result=True) == 0


def test_real_cuda_execution_still_counts_gpu_reserved_time(app, admin, workspace):
    """真实 cuda 作业跑满 600 秒，GPU 预留时长照常计入约 600 秒。"""
    with ExitStack() as stack:
        worker, node = attach_node(app, admin, workspace, stack, "真实节点", cuda_available=True)
        seconds = _run_cuda_job(app, admin, workspace, worker, node, mock_result=False)
        assert 590 <= seconds <= 610, seconds
