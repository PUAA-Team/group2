from contextlib import ExitStack
import secrets
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select

from model_platform.compute_models import ComputeDevice
from test_compute import enrollment, registration
from test_device_purposes import data


def attach_inventory(app, admin, workspace, stack, name, *, host_id=None, gpu_uuid="GPU-0"):
    _, code = enrollment(admin, workspace, name=name)
    key = secrets.token_urlsafe(32)
    payload = registration(code, key, installation_id=str(uuid4()), machine_id=secrets.token_hex(32))
    inventory = payload["inventory"]
    inventory["runtime"]["trainers"] = ["text-classifier-v1"]
    if host_id is not None:
        inventory["host_id"] = host_id
    inventory.update({
        "isolation": "container", "metrics_source": "cgroup",
        "host_cpu_count": 16, "host_memory_mb": 65536,
        "devices": [
            {"uuid": f"cpu-{name}", "kind": "cpu", "name": "CPU", "memory_mb": 4096, "utilization": 10, "used_memory_mb": 512, "driver": None},
            {"uuid": gpu_uuid, "kind": "cuda", "name": "RTX 4060", "memory_mb": 8192, "utilization": 5, "used_memory_mb": 100, "driver": "test"},
        ],
    })
    worker = stack.enter_context(TestClient(app))
    node = data(worker.post("/api/worker/v1/register", json=payload))["node_id"]
    worker.headers["Authorization"] = "Bearer " + key
    return worker, node


def test_resource_summary_dedupes_same_host_and_keeps_unknown_hosts_separate(app, admin, workspace):
    with ExitStack() as stack:
        _, shared_a = attach_inventory(app, admin, workspace, stack, "同宿主甲", host_id="host-shared", gpu_uuid="GPU-SHARED")
        _, shared_b = attach_inventory(app, admin, workspace, stack, "同宿主乙", host_id="host-shared", gpu_uuid="GPU-SHARED")
        attach_inventory(app, admin, workspace, stack, "其他宿主", host_id="host-other", gpu_uuid="GPU-OTHER")
        attach_inventory(app, admin, workspace, stack, "未知甲", gpu_uuid="GPU-UNKNOWN")
        attach_inventory(app, admin, workspace, stack, "未知乙", gpu_uuid="GPU-UNKNOWN")
        result = admin.get(f"/api/v1/workspaces/{workspace}/resources", params={"include_summary": "true"})
        assert result.status_code == 200, result.text
        summary = result.json()["summary"]
        assert summary == {
            "nodes": {"total": 5, "online": 5},
            "cpu": {"total": 4, "occupied": 0, "disconnected_occupied": 0},
            "cuda": {"total": 4, "occupied": 0, "disconnected_occupied": 0},
        }
        assert summary["cuda"]["total"] == 4
        with app.state.sessions() as db:
            shared_device = db.scalar(select(ComputeDevice).where(
                ComputeDevice.node_id == shared_a, ComputeDevice.kind == "cuda",
            ))
            shared_device.reserved_execution_id = "exe-summary-test"
            db.commit()
        occupied = admin.get(f"/api/v1/workspaces/{workspace}/resources", params={"include_summary": "true"}).json()["summary"]
        assert occupied["cuda"]["occupied"] == 1
        assert occupied["cuda"]["total"] == 4
        assert shared_b
