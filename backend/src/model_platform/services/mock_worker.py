"""Controller-owned simulation, using ordinary leases and execution events."""
from datetime import timedelta
from secrets import token_hex

from sqlalchemy import select, update

from ..compute_models import MANAGED_MOCK_PREFIX, ComputeNode
from ..compute_schemas import InventoryInput
from ..database import new_id, utcnow
from ..errors import Problem
from ..job_models import Execution, Job
from ..job_schemas import EventInput, FinishInput
from ..models import Workspace
from ..permissions import require_admin, workspace_access
from .common import audit, commit
from .compute import inventory_update, lock_node
from .compute_views import node_view
from .executions import add_event, finish
from .resource_policies import node_is_online
from .scheduler import claim


def managed_nodes():
    return ComputeNode.installation_id.startswith(MANAGED_MOCK_PREFIX, autoescape=True)


def create_mock_node(db, settings, actor, payload):
    require_admin(db, actor, "resources.manage")
    workspace_access(db, actor, payload.workspace_id, "resources.manage")
    db.execute(update(Workspace).where(Workspace.id == payload.workspace_id)
               .values(revision=Workspace.revision))
    if db.scalar(select(ComputeNode.id).where(
        managed_nodes(), ComputeNode.workspace_id == payload.workspace_id,
        ComputeNode.revoked.is_(False),
    ).limit(1)):
        raise Problem(409, "MOCK_NODE_EXISTS", "本空间已有托管模拟节点，请先退役旧节点")
    node = ComputeNode(
        id=new_id("nod"), workspace_id=payload.workspace_id, name=payload.name,
        installation_id=new_id("managedmock"), machine_id=token_hex(32),
        credential_digest=token_hex(32), credential_expires_at=utcnow(),
        approved=True, slots=1,
    )
    db.add(node)
    db.flush()
    inventory_update(db, node, InventoryInput(
        hostname="托管模拟", platform="Mock", cpu_count=1, memory_mb=0, is_mock=True,
        runtime={"cuda_available": True, "execution_contract_version": 1,
                 "trainers": ["text-classifier-v1", "image-classifier-v1", "qwen-lora-v1"]},
        devices=[{"uuid": "mock-cpu", "kind": "cpu", "name": "模拟 CPU（不调度）", "memory_mb": 0}]
        + [{"uuid": f"mock-gpu-{i}", "kind": "cuda", "name": f"Mock GPU {i}",
            "memory_mb": payload.memory_mb} for i in range(1, payload.gpu_count + 1)],
    ))
    audit(db, actor, "resources.mock.create", node.id, node.workspace_id)
    commit(db)
    return node_view(db, node, settings)


def run_mock(sessions, settings):
    """One short scheduling pass; no datasets, weights, network or GPU are opened."""
    with sessions() as db:
        ids = list(db.scalars(select(ComputeNode.id).where(managed_nodes(),
                                                         ComputeNode.revoked.is_(False))))
        if not ids:
            return False
        queued_spaces = set(db.scalars(select(Job.workspace_id).where(
            Job.mock.is_(True), Job.status == "queued").distinct()))
    completed = False
    for node_id in ids:
        with sessions() as db:
            node = db.get(ComputeNode, node_id)
            if not node or node.revoked:
                continue
            if not node_is_online(node, settings, utcnow() + timedelta(seconds=min(5, settings.node_timeout_seconds / 2))):
                lock_node(db, node)
                if node.revoked:
                    continue
                node.last_seen_at = utcnow()
                commit(db)
            pending = db.scalar(select(Execution.id).where(
                Execution.node_id == node.id, Execution.finished_at.is_(None)).limit(1))
            if pending:
                execution_id = pending
            elif node.workspace_id in queued_spaces:
                assigned = claim(db, node, settings, [])
                if not assigned:
                    continue
                execution_id = assigned["execution_id"]
            else:
                continue
            execution = db.get(Execution, execution_id)
            job = db.get(Job, execution.job_id)
            if not job.mock:
                raise RuntimeError("托管模拟节点不能执行真实任务")
            if not execution.event_seq and job.status != "stopping":
                add_event(db, node, execution_id, EventInput(seq=1, type="started", payload={}))
                add_event(db, node, execution_id, EventInput(seq=2, type="log", payload={
                    "level": "INFO", "message": f"已成组调度 {job.gpu_count} 张模拟 GPU；不会启动真实训练",
                }))
            finish(db, node, execution_id, FinishInput(status="succeeded", result={
                "simulated": True, "gpu_count": job.gpu_count,
            }), settings)
            completed = True
    return completed
