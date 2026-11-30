import secrets
from contextlib import ExitStack
from uuid import uuid4

from fastapi.testclient import TestClient

from test_compute import enrollment, registration
from test_device_purposes import claim, data
from test_jobs import prepare, submit


def attach_node(app, admin, workspace, stack, name, *, mock=False):
    """接入一个无真实 GPU 的节点：运行时 cuda_available 为 False；mock 节点
    另带一块型号以 mock 开头的 cuda 设备（42-1 的 mock GeForce RTX 4090），
    真实节点带一块普通 cuda 设备。清单必须恰含一个 CPU 设备。"""
    _, code = enrollment(admin, workspace, name=name)
    key = secrets.token_urlsafe(32)
    payload = registration(code, key, installation_id=str(uuid4()), machine_id=secrets.token_hex(32))
    payload["inventory"]["runtime"] = {
        **payload["inventory"]["runtime"], "cuda_available": False,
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


def test_mock_node_claims_only_explicitly_assigned_cuda_job(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    with ExitStack() as stack:
        worker, node = attach_node(app, admin, workspace, stack, "mock-演示节点", mock=True)
        assigned = submit(admin, base, {**payload, "device_kind": "cuda", "node_id": node})
        assert data(admin.get(base + f"/jobs/{assigned['id']}"))["queue_reason_code"] == "waiting"
        lease = claim(worker)
        assert lease is not None and lease["job_id"] == assigned["id"]
        assert lease["device"]["kind"] == "cuda"
        data(worker.post(f"/api/worker/v1/executions/{lease['execution_id']}/finish",
                         json={"status": "failed", "error": "验收后释放"}))
        free = submit(admin, base, {**payload, "device_kind": "cuda"})
        assert claim(worker) is None
        assert data(admin.get(base + f"/jobs/{free['id']}"))["status"] == "queued"


def test_unassigned_cuda_job_is_not_silently_sent_to_mock_node(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    with ExitStack() as stack:
        mock_worker, _ = attach_node(app, admin, workspace, stack, "mock-演示节点", mock=True)
        real_worker, real_node = attach_node(app, admin, workspace, stack, "真实节点")
        free = submit(admin, base, {**payload, "device_kind": "cuda"})
        assert claim(mock_worker) is None
        other = submit(admin, base, {**payload, "device_kind": "cuda", "node_id": real_node})
        assert claim(mock_worker) is None
        assert claim(real_worker) is None
        assert data(admin.get(base + f"/jobs/{free['id']}"))["status"] == "queued"
        assert data(admin.get(base + f"/jobs/{other['id']}"))["status"] == "queued"
