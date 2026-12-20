"""训练助手只读工具。服务端决定身份、工作空间和允许返回的字段。"""
from sqlalchemy import func, select

from ..database import aware, utcnow
from ..job_models import Job
from ..permissions import workspace_access
from .common import audit, commit
from .jobs import queue_reason
from .resource_policies import configured_devices, node_accepts_tasks, purpose_matches


def _jobs(db, settings, actor, workspace_id, payload):
    workspace_access(db, actor, workspace_id, "training.read")
    query = select(Job).where(Job.workspace_id == workspace_id, Job.created_by == actor.id, Job.kind == "train")
    if payload.tool == "detail":
        query = query.where(Job.id == payload.job_id)
    elif payload.tool == "active":
        query = query.where(Job.status.in_(("queued", "preparing", "running", "stopping")))
    elif payload.tool != "recent":
        query = query.where(Job.status == payload.tool)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    jobs = db.scalars(query.order_by(Job.created_at.desc(), Job.id).limit(payload.limit)).all()
    rows = []
    for job in jobs:
        result = job.result or {}
        rows.append({
            "id": job.id, "name": job.name, "kind": job.kind, "status": job.status,
            "created_at": aware(job.created_at).isoformat(), "device_kind": job.device_kind,
            "mock": job.mock, "gpu_count": job.gpu_count,
            "model_version_id": job.model_version_id, "dataset_version_id": job.dataset_version_id,
            "config": {"batch_size": job.config.get("batch_size")},
            "queue_reason": queue_reason(db, job, settings)[1],
            "result": {key: result[key] for key in ("failure_stage", "failure_code")
                       if isinstance(result.get(key), str) and len(result[key]) <= 64},
        })
    return rows, total


def _resources(db, settings, actor, workspace_id, limit):
    workspace_access(db, actor, workspace_id, "resources.read")
    nodes = {}
    for node, device, purpose in configured_devices(db, workspace_id, actor):
        if not purpose_matches(purpose, "train"):
            continue
        accepting = node_accepts_tasks(node, settings)
        row = nodes.setdefault(node.id, {"name": node.name, "accepting": accepting,
                                         "mock": bool((node.inventory or {}).get("is_mock")),
                                         "gpu": 0, "idle_gpu": 0, "cpu": 0})
        if device.kind == "cuda":
            row["gpu"] += 1
            if accepting and not device.reserved_execution_id:
                row["idle_gpu"] += 1
        elif device.kind == "cpu":
            row["cpu"] += 1
    items = sorted(nodes.values(), key=lambda row: (-row["idle_gpu"], row["name"]))
    return items[:limit], len(items)


def query_tool(db, settings, actor, workspace_id, payload):
    workspace_access(db, actor, workspace_id, "assistants.use")
    if payload.tool == "resources":
        rows, total = _resources(db, settings, actor, workspace_id, payload.limit)
    else:
        rows, total = _jobs(db, settings, actor, workspace_id, payload)
    observed = utcnow().isoformat()
    audit(db, actor, "agent." + payload.tool, f"{len(rows)}/{total}", workspace_id)
    commit(db)
    return {"tool": payload.tool, "rows": rows, "total": total, "observed_at": observed}
