"""空间用量账单：执行预留时长、存储、智能 Token 与任务状态统计。"""
from collections import Counter
from datetime import datetime, time, timezone

from sqlalchemy import func, select

from ..assistant_models import AssistantRequest
from ..database import aware, utcnow
from ..errors import Problem
from ..governance_models import StoredObject
from ..job_models import Execution, Job
from ..models import Membership, User
from .catalog_filters import BUSINESS_ZONE
from .common import serialize


def period_bounds(created_from=None, created_to=None):
    if created_from and created_to and created_from > created_to:
        raise Problem(422, "INVALID_DATE_RANGE", "开始日期不能晚于结束日期")
    start = datetime.combine(created_from, time.min, BUSINESS_ZONE).astimezone(timezone.utc) if created_from else None
    end = datetime.combine(created_to, time.max, BUSINESS_ZONE).astimezone(timezone.utc) if created_to else None
    return start, end


def empty_compute_usage():
    return {
        "gpu_seconds": 0.0, "gpu_active_seconds": 0.0, "gpu_completed_seconds": 0.0,
        "cpu_seconds": 0.0, "cpu_active_seconds": 0.0, "cpu_completed_seconds": 0.0,
    }


def empty_jobs():
    return {"total": 0, "draft": 0, "queued": 0, "active": 0, "succeeded": 0,
            "failed": 0, "stopped": 0, "cancelled": 0}


def _add_duration(target, device_kind, seconds, active):
    prefix = "gpu" if device_kind == "cuda" else "cpu"
    target[f"{prefix}_seconds"] += seconds
    target[f"{prefix}_{'active' if active else 'completed'}_seconds"] += seconds


def execution_usage(db, workspace_id=None, start=None, end=None, kinds=None):
    query = (select(Job.created_by, Job.kind, Job.device_kind, Execution.created_at, Execution.finished_at)
        .select_from(Execution).join(Job, Job.id == Execution.job_id)
        .where(Job.mock.is_(False)))
    if workspace_id:
        query = query.where(Job.workspace_id == workspace_id)
    if kinds is not None:
        query = query.where(Job.kind.in_(kinds))
    if start:
        query = query.where(Execution.created_at >= start)
    if end:
        query = query.where(Execution.created_at <= end)
    now = utcnow()
    total = empty_compute_usage()
    by_user, by_kind = {}, {}
    for user_id, kind, device_kind, created_at, finished_at in db.execute(query).all():
        if not created_at:
            continue
        active = finished_at is None
        seconds = max(0.0, (aware(finished_at or now) - aware(created_at)).total_seconds())
        _add_duration(total, device_kind, seconds, active)
        _add_duration(by_user.setdefault(user_id, empty_compute_usage()), device_kind, seconds, active)
        _add_duration(by_kind.setdefault(kind, empty_compute_usage()), device_kind, seconds, active)
    return total, by_user, by_kind


def job_usage(db, workspace_id, start=None, end=None):
    query = select(Job.created_by, Job.status, func.count()).where(
        Job.workspace_id == workspace_id, Job.mock.is_(False))
    if start:
        query = query.where(Job.created_at >= start)
    if end:
        query = query.where(Job.created_at <= end)
    total = empty_jobs()
    by_user = {}
    for user_id, status, count in db.execute(query.group_by(Job.created_by, Job.status)).all():
        bucket = by_user.setdefault(user_id, empty_jobs())
        for item in (total, bucket):
            item["total"] += count
            if status in {"preparing", "running", "ready", "stopping"}:
                item["active"] += count
            elif status in item:
                item[status] += count
    return total, by_user


def storage_usage_in_period(db, workspace_id, start=None, end=None):
    query = select(StoredObject.owner_id, StoredObject.size_bytes).where(StoredObject.workspace_id == workspace_id)
    if start:
        query = query.where(StoredObject.created_at >= start)
    if end:
        query = query.where(StoredObject.created_at <= end)
    total, by_user = 0, {}
    for owner_id, size in db.execute(query).all():
        total += size
        if owner_id:
            by_user[owner_id] = by_user.get(owner_id, 0) + size
    return total, by_user


def assistant_usage_in_period(db, workspace_id, start=None, end=None):
    query = select(AssistantRequest.created_by, AssistantRequest.usage).where(
        AssistantRequest.workspace_id == workspace_id, AssistantRequest.confirmed_at.is_not(None))
    if start:
        query = query.where(AssistantRequest.confirmed_at >= start)
    if end:
        query = query.where(AssistantRequest.confirmed_at <= end)
    requests, tokens, by_user, tokens_by_user = 0, 0, {}, {}
    for user_id, usage in db.execute(query).all():
        requests += 1
        by_user[user_id] = by_user.get(user_id, 0) + 1
        total = (usage or {}).get("total_tokens")
        if isinstance(total, int):
            tokens += total
            tokens_by_user[user_id] = tokens_by_user.get(user_id, 0) + total
    return requests, tokens, by_user, tokens_by_user


def _rounded_usage(value):
    return {key: round(amount, 1) for key, amount in value.items()}


def workspace_usage_summary(db, workspace_id, created_from=None, created_to=None):
    from .budgets import workspace_budget_view

    start, end = period_bounds(created_from, created_to)
    budget = workspace_budget_view(db, workspace_id)
    members = db.execute(
        select(Membership, User).join(User, User.id == Membership.user_id)
        .where(Membership.workspace_id == workspace_id).order_by(User.account)
    ).all()
    compute_total, compute_by_user, compute_by_kind = execution_usage(db, workspace_id, start, end)
    jobs_total, jobs_by_user = job_usage(db, workspace_id, start, end)
    storage_total, storage_by_user = storage_usage_in_period(db, workspace_id, start, end)
    requests_total, tokens_total, requests_by_user, tokens_by_user = assistant_usage_in_period(db, workspace_id, start, end)
    member_bills = [
        {
            "user_id": user.id, "account": user.account, "display_name": user.display_name,
            "role": member.role, "quota": member.quota,
            "storage_bytes": int(storage_by_user.get(user.id, 0)),
            "jobs": jobs_by_user.get(user.id, empty_jobs()),
            **_rounded_usage(compute_by_user.get(user.id, empty_compute_usage())),
            "assistant_requests": int(requests_by_user.get(user.id, 0)),
            "assistant_tokens": int(tokens_by_user.get(user.id, 0)),
        }
        for member, user in members
    ]
    return {
        "workspace_id": workspace_id,
        "period": {
            "created_from": created_from.isoformat() if created_from else None,
            "created_to": created_to.isoformat() if created_to else None,
            "timezone": "Asia/Shanghai",
        },
        "budget": budget,
        "usage": {
            **_rounded_usage(compute_total),
            "storage_bytes": int(storage_total),
            "assistant_requests": int(requests_total),
            "assistant_tokens": int(tokens_total),
            "jobs": jobs_total,
        },
        "by_kind": [{"kind": kind, **_rounded_usage(value)} for kind, value in sorted(compute_by_kind.items())],
        "members": member_bills,
    }


def resource_totals(db, actions, space, kinds):
    """管理统计复用统一执行计量口径，补充运行中与 CPU 预留时长。"""
    allowed = (["dataset", "candidate"] if "datasets.read" in actions else []) + (["artifact"] if "models.read" in actions else [])
    files = select(func.sum(StoredObject.size_bytes)).where(StoredObject.kind.in_(allowed))
    if space:
        files = files.where(StoredObject.workspace_id == space)
    usage, _, _ = execution_usage(db, space, kinds=kinds or [])
    query = select(AssistantRequest).where(AssistantRequest.confirmed_at.is_not(None))
    if space:
        query = query.where(AssistantRequest.workspace_id == space)
    requests = db.scalars(query).all() if "assistants.use" in actions else []
    known_tokens = [item.usage["total_tokens"] for item in requests if type(item.usage.get("total_tokens")) is int]
    return {
        "storage_bytes": (db.scalar(files) or 0) if allowed else None,
        "gpu_reserved_seconds": round(usage["gpu_seconds"]) if kinds else None,
        "gpu_active_seconds": round(usage["gpu_active_seconds"]) if kinds else None,
        "gpu_completed_seconds": round(usage["gpu_completed_seconds"]) if kinds else None,
        "cpu_reserved_seconds": round(usage["cpu_seconds"]) if kinds else None,
        "cpu_active_seconds": round(usage["cpu_active_seconds"]) if kinds else None,
        "confirmed_assistant_requests": len(requests) if "assistants.use" in actions else None,
        "reported_assistant_tokens": sum(known_tokens) if known_tokens else None,
        "assistant_states": dict(Counter(item.status for item in requests)),
    }
