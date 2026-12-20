from collections import defaultdict
from datetime import timedelta

from sqlalchemy import func, or_, select

from ..compute_models import ComputeDevice, ComputeNode
from ..database import aware, utcnow
from ..governance_models import DevicePolicy
from ..job_models import Job
from ..models import User
from .jobs import ACTIVE, queue_reason
from .resource_policies import node_accepts_tasks, node_is_online, policy_allows

STATUS_GROUPS = (
    ("succeeded", "已完成", {"succeeded"}),
    ("running", "运行中", {"preparing", "running", "ready", "stopping"}),
    ("queued", "排队中", {"queued"}),
    ("failed", "失败", {"failed"}),
    ("stopped", "已停止/取消", {"stopped", "cancelled"}),
)


def _job_scope(workspace_id, start, end):
    conditions = [
        Job.created_at >= start,
        Job.created_at <= end,
        Job.status != "draft",
        Job.mock.is_(False),
    ]
    if workspace_id is not None:
        conditions.append(Job.workspace_id == workspace_id)
    return conditions


def _job_statistics(db, workspace_id, start, end):
    conditions = _job_scope(workspace_id, start, end)
    counted = dict(db.execute(
        select(Job.status, func.count(Job.id)).where(*conditions).group_by(Job.status)
    ).all())
    slices = []
    known = set()
    for key, label, statuses in STATUS_GROUPS:
        known.update(statuses)
        slices.append({"key": key, "label": label,
                       "count": sum(counted.get(status, 0) for status in statuses)})
    other = sum(count for status, count in counted.items() if status not in known)
    if other:
        slices.append({"key": "other", "label": "其他", "count": other})
    total = sum(item["count"] for item in slices)
    return {"total": total, "slices": slices}


def _user_statistics(db, workspace_id, start, end):
    conditions = _job_scope(workspace_id, start, end)
    rows = db.execute(
        select(Job.created_by, User.display_name, func.count(Job.id).label("job_count"))
        .join(User, User.id == Job.created_by)
        .where(*conditions)
        .group_by(Job.created_by, User.display_name)
        .order_by(func.count(Job.id).desc(), User.display_name, Job.created_by)
    ).all()
    slices = [{"key": user_id, "label": name, "count": count} for user_id, name, count in rows[:5]]
    if len(rows) > 5:
        slices.append({
            "key": "other",
            "label": "其他",
            "count": sum(count for _, _, count in rows[5:]),
        })
    return {
        "total_users": len(rows),
        "total_jobs": sum(count for _, _, count in rows),
        "slices": slices,
    }


def _gpu_resources(db, settings, actor, workspace_id, now):
    assigned = or_(ComputeDevice.present.is_(True), ComputeDevice.reserved_execution_id.is_not(None))
    query = (
        select(ComputeNode, ComputeDevice, DevicePolicy.value)
        .join(ComputeDevice, ComputeDevice.node_id == ComputeNode.id)
        .outerjoin(DevicePolicy, DevicePolicy.id == ComputeDevice.id)
        .where(ComputeNode.approved.is_(True), ComputeNode.revoked.is_(False),
               ComputeDevice.kind == "cuda", assigned)
        .order_by(ComputeNode.id, ComputeDevice.hardware_id)
    )
    if workspace_id is not None:
        query = query.where(ComputeNode.workspace_id == workspace_id)

    physical = {}
    for node, device, rule in db.execute(query):
        inventory = node.inventory or {}
        if inventory.get("is_mock"):
            continue
        host_id = inventory.get("host_id")
        host = f"host:{host_id}" if host_id else f"node:{node.id}"
        key = (host, device.hardware_id)
        item = physical.setdefault(key, {
            "model": device.name or "未知型号",
            "eligible": False,
            "reserved_online": [],
        })
        if device.reserved_execution_id:
            item["reserved_online"].append(node_is_online(node, settings, now))
        elif device.present and node_accepts_tasks(node, settings, now) and policy_allows(rule or {}, actor):
            item["eligible"] = True

    models = defaultdict(lambda: {"total": 0, "occupied": 0, "idle": 0, "unavailable": 0})
    totals = {"occupied": 0, "idle": 0, "unavailable": 0}
    for item in physical.values():
        if item["reserved_online"]:
            state = "occupied" if any(item["reserved_online"]) else "unavailable"
        else:
            state = "idle" if item["eligible"] else "unavailable"
        models[item["model"]][state] += 1
        models[item["model"]]["total"] += 1
        totals[state] += 1

    grouped = [
        {"model": model, **counts}
        for model, counts in sorted(models.items(), key=lambda pair: (-pair[1]["total"], pair[0]))
    ]
    total = sum(totals.values())
    return {
        "total": total,
        "schedulable": totals["occupied"] + totals["idle"],
        "occupied": totals["occupied"],
        "idle": totals["idle"],
        "unavailable": totals["unavailable"],
        "models": grouped,
    }


def _queue_statistics(db, settings, actor, workspace_id, now):
    scope = [Job.mock.is_(False)]
    if workspace_id is not None:
        scope.append(Job.workspace_id == workspace_id)
    queued = db.scalar(select(func.count(Job.id)).where(*scope, Job.status == "queued")) or 0
    running = db.scalar(select(func.count(Job.id)).where(*scope, Job.status.in_(ACTIVE))) or 0
    mine = db.scalar(select(func.count(Job.id)).where(
        *scope, Job.status == "queued", Job.created_by == actor.id
    )) or 0
    jobs = db.scalars(
        select(Job).where(*scope, Job.status == "queued").order_by(Job.created_at, Job.id).limit(5)
    ).all()
    rows = []
    for job in jobs:
        reason_code, reason = queue_reason(db, job, settings)
        waited = max(0, int((now - aware(job.created_at)).total_seconds()))
        rows.append({
            "id": job.id,
            "name": job.name,
            "created_at": job.created_at,
            "waited_seconds": waited,
            "reason_code": reason_code or "waiting",
            "reason": reason or "等待可用资源或执行额度",
        })
    return {"queued": queued, "running": running, "mine": mine, "jobs": rows}


def resource_dashboard(db, settings, actor, *, workspace_id=None, days=7):
    now = utcnow()
    start = now - timedelta(days=days)
    return {
        "period": {"days": days, "start_at": start, "end_at": now},
        "generated_at": now,
        "jobs": _job_statistics(db, workspace_id, start, now),
        "users": _user_statistics(db, workspace_id, start, now),
        "gpu": _gpu_resources(db, settings, actor, workspace_id, now),
        "queue": _queue_statistics(db, settings, actor, workspace_id, now),
    }
