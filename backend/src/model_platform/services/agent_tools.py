"""训练助手只读工具。服务端决定身份、工作空间和允许返回的字段。"""
import math

from sqlalchemy import func, select

from ..database import aware, utcnow
from ..job_models import Job
from ..models import Dataset, DatasetVersion, ModelAsset, ModelVersion
from ..permissions import workspace_access
from .common import audit, commit
from .jobs import queue_reason
from .resource_policies import configured_devices, node_accepts_tasks, purpose_matches


def _jobs(db, settings, actor, workspace_id, payload):
    kind = {"evaluations": "evaluate", "services": "service"}.get(payload.tool, "train")
    workspace_access(db, actor, workspace_id, "services.read" if kind == "service" else "training.read")
    query = select(Job).where(Job.workspace_id == workspace_id, Job.created_by == actor.id, Job.kind == kind)
    if payload.tool == "detail":
        query = query.where(Job.id == payload.job_id)
    elif payload.tool == "active":
        query = query.where(Job.status.in_(("queued", "preparing", "running", "stopping")))
    elif payload.tool not in {"recent", "evaluations", "services"}:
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
            "has_output_model": job.status == "succeeded" and not job.mock and bool(job.output_model_version_id),
            "metrics": {key: value for key in ("accuracy", "macro_f1", "loss", "validation_loss", "perplexity")
                        if job.status == "succeeded" and not job.mock
                        and type(value := result.get(key)) in (float, int) and math.isfinite(value)},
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


def _assets(db, actor, workspace_id, tool, limit):
    workspace_access(db, actor, workspace_id, tool + ".read")
    if tool == "datasets":
        query = select(DatasetVersion, Dataset).join(Dataset).where(
            Dataset.workspace_id == workspace_id, Dataset.archived.is_(False), DatasetVersion.status == "available")
        rows = db.execute(query.order_by(DatasetVersion.created_at.desc(), DatasetVersion.id).limit(limit))
        items = [{"id": asset.id, "name": asset.name, "task_type": asset.task_type, "version_id": version.id,
                  "version": f"v{version.number}", "samples": version.sample_count,
                  "training_ready": (version.provenance or {}).get("partition") not in {"validation", "test"}
                  and asset.task_type in {"text_classification", "image_classification", "llm_sft"}}
                 for version, asset in rows]
    else:
        query = select(ModelVersion, ModelAsset).join(ModelAsset).where(
            ModelAsset.workspace_id == workspace_id, ModelAsset.archived.is_(False))
        rows = db.execute(query.order_by(ModelVersion.created_at.desc(), ModelVersion.id).limit(limit))
        items = [{"id": asset.id, "name": asset.name, "task_type": asset.task_type, "version_id": version.id,
                  "version": version.version, "training_ready": bool(version.source_ref),
                  "available": version.status == "available" and version.source_ref.startswith(("artifact://", "upload://"))}
                 for version, asset in rows]
    return items, db.scalar(select(func.count()).select_from(query.subquery()))


def query_tool(db, settings, actor, workspace_id, payload, *, persist=True):
    workspace_access(db, actor, workspace_id, "assistants.use")
    if payload.tool == "resources":
        rows, total = _resources(db, settings, actor, workspace_id, payload.limit)
    elif payload.tool in {"datasets", "models"}:
        rows, total = _assets(db, actor, workspace_id, payload.tool, payload.limit)
    else:
        rows, total = _jobs(db, settings, actor, workspace_id, payload)
    observed = utcnow().isoformat()
    audit(db, actor, "agent." + payload.tool, f"{len(rows)}/{total}", workspace_id)
    if persist:
        commit(db)
    return {"tool": payload.tool, "rows": rows, "total": total, "observed_at": observed}
