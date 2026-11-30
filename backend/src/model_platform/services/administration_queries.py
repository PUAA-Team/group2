from collections import Counter
from datetime import timedelta, timezone

from sqlalchemy import and_, func, or_, select

from ..database import aware, utcnow
from ..job_models import Job
from ..models import AuditEvent, Dataset, DatasetVersion, Membership, ModelAsset, ModelVersion, User, Workspace
from ..permissions import effective_policy
from .common import page_data, search_query, serialize
from .console import job_summary
from .governance_statistics import asset_bytes, resource_totals
from .catalog_filters import filter_catalog


def global_catalog(db, kind, q, space, status, job_kind, page, page_size, allowed_kinds, filters=None, task_type=None):
    model = {"datasets": Dataset, "models": ModelAsset, "jobs": Job, "audit": AuditEvent}[kind]
    query = select(model)
    if space:
        query = query.where(model.workspace_id == space)
    query = filter_catalog(query, model, kind, filters)
    if task_type and kind in {'datasets', 'models'}:
        query = query.where(model.task_type == task_type)
    if kind == "jobs":
        query = query.where(Job.kind.in_(allowed_kinds))
        if status:
            query = query.where(Job.status == status)
        if job_kind:
            query = query.where(Job.kind == job_kind)
    if kind in {'datasets', 'models'} and status in {'active', 'archived'}:
        query = query.where(model.archived.is_(status == 'archived'))
    if kind == "audit" and status:
        query = query.where(AuditEvent.result == status)
    column = AuditEvent.action if kind == "audit" else model.name
    rows, pagination = page_data(db, search_query(query, q, column).order_by(model.created_at.desc()), page, page_size)
    for row in rows:
        if kind == "jobs":
            row.update(job_summary(db, db.get(Job, row["id"])))
            row.pop("artifact_key", None)
        workspace = db.get(Workspace, row["workspace_id"]) if row.get("workspace_id") else None
        owner_id = row.get("actor_id") or row.get("created_by")
        if kind in {'datasets', 'models'}:
            owner_id = db.scalar(select(AuditEvent.actor_id).where(AuditEvent.target_id == row['id'],
                AuditEvent.action == kind + '.create').order_by(AuditEvent.created_at, AuditEvent.id).limit(1))
        owner = db.get(User, owner_id) if owner_id else None
        row.update(workspace_name=workspace.name if workspace else "全平台", actor_name=owner.display_name if owner else "—")
        if kind in {"datasets", "models"}:
            row['storage_bytes'] = asset_bytes(db, kind, row['id'])
            version_type = DatasetVersion if kind == "datasets" else ModelVersion
            key = version_type.dataset_id if kind == "datasets" else version_type.model_id
            latest = db.scalar(select(version_type).where(key == row["id"]).order_by(version_type.created_at.desc(), version_type.id.desc()).limit(1))
            row["latest_version"] = serialize(latest) if latest else None
    return rows, pagination


def audit_export_page(db, q, space, status, filters, cursor=None, page_size=1000):
    """游标分页取一页审计事件（stage 29-5，供审计导出流式输出使用）：与 global_catalog
    的 audit 分支同一筛选口径（空间 / 对象类型 / 操作代码 / 日期范围 / 关键词 / 结果状态），
    排序固定为 (created_at DESC, id ASC)，游标为上页末条的 (created_at, id)。

    不再用偏移分页：导出中途如有新审计事件写入，偏移分页会在页边界重复或漏行；
    游标只取上页末条之后的行，新事件落在游标之前不重取、落在游标之后按序出现。
    返回 (rows, next_cursor)，取不满一页时 next_cursor 为 None，表示已到末尾。
    行内同样补 workspace_name / actor_name，与 global_catalog 的 audit 行形状一致。"""
    query = select(AuditEvent)
    if space:
        query = query.where(AuditEvent.workspace_id == space)
    query = filter_catalog(query, AuditEvent, 'audit', filters)
    if status:
        query = query.where(AuditEvent.result == status)
    if cursor is not None:
        created_at, event_id = cursor
        query = query.where(or_(AuditEvent.created_at < created_at,
            and_(AuditEvent.created_at == created_at, AuditEvent.id > event_id)))
    query = search_query(query, q, AuditEvent.action).order_by(AuditEvent.created_at.desc(), AuditEvent.id.asc())
    events = db.scalars(query.limit(page_size)).all()
    rows = []
    for event in events:
        row = serialize(event)
        workspace = db.get(Workspace, row['workspace_id']) if row.get('workspace_id') else None
        owner = db.get(User, row.get('actor_id')) if row.get('actor_id') else None
        row.update(workspace_name=workspace.name if workspace else '全平台', actor_name=owner.display_name if owner else '—')
        rows.append(row)
    next_cursor = (events[-1].created_at, events[-1].id) if len(events) == page_size else None
    return rows, next_cursor


def statistics(db, actor, space=None, filters=None):
    actions, _ = effective_policy(db, actor)
    counts = {}
    for key, model, action in [("users", User, "users.manage"), ("datasets", Dataset, "datasets.read"), ("models", ModelAsset, "models.read")]:
        query = select(func.count()).select_from(model)
        if space and hasattr(model, "workspace_id"):
            query = query.where(model.workspace_id == space)
        if space and model is User:
            query = query.join(Membership, Membership.user_id == User.id).where(Membership.workspace_id == space)
        if model is not User and filters:
            query = filter_catalog(query, model, key, filters)
        counts[key] = db.scalar(query) if action in actions else None
    kinds = (["train", "evaluate"] if "training.read" in actions else []) + (["service"] if "services.read" in actions else [])
    query = select(Job).where(Job.kind.in_(kinds))
    if space:
        query = query.where(Job.workspace_id == space)
    if filters:
        query = filter_catalog(query, Job, "jobs", filters)
    jobs = db.scalars(query).all()
    states = Counter(job.status for job in jobs)
    counts.update(jobs=len(jobs), active=sum(states[key] for key in ["preparing", "running", "ready", "stopping"]), queued=states["queued"], failed=states["failed"])
    business_zone = timezone(timedelta(hours=8))
    now = utcnow().astimezone(business_zone); trend = {}
    for day in range(13, -1, -1):
        key = (now - timedelta(days=day)).date().isoformat()
        trend[key] = {"date": key, "train": 0, "evaluate": 0, "service": 0}
    distribution = Counter()
    for job in jobs:
        day = aware(job.created_at).astimezone(business_zone).date().isoformat()
        if day in trend:
            trend[day][job.kind] += 1
        distribution[job.workspace_id] += 1
    spaces = [{"id": item.id, "name": item.name, "jobs": distribution[item.id]} for item in db.scalars(select(Workspace).where(Workspace.id == space) if space else select(Workspace))]
    failures = Counter(job.result.get('failure_stage') if isinstance(job.result.get('failure_stage'), str) else 'unreported' for job in jobs if job.status == 'failed')
    return {"counts": counts, "states": dict(states), "trend": list(trend.values()), "workspaces": spaces, "timezone": "Asia/Shanghai",
        'resources': resource_totals(db, actions, space, kinds, filters), 'failure_stages': dict(failures)}
