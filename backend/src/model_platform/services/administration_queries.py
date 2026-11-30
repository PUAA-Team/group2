import base64
import binascii
from collections import Counter
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, func, or_, select

from ..database import aware, utcnow
from ..errors import Problem
from ..job_models import Job
from ..models import AuditEvent, Dataset, DatasetVersion, Membership, ModelAsset, ModelVersion, User, Workspace
from ..permissions import effective_policy
from .common import page_data, search_query, serialize
from .console import job_summaries
from .governance_statistics import asset_bytes, resource_totals
from .catalog_filters import filter_catalog


def global_catalog(db, kind, q, space, status, job_kind, page, page_size, allowed_kinds, filters=None, task_type=None):
    # stage 33-3：audit 分支已删除——管理端目录审计自 31-2 起改走游标分页的
    # audit_catalog_page，global_catalog 不再受理 kind="audit"（传入即 KeyError）。
    model = {"datasets": Dataset, "models": ModelAsset, "jobs": Job}[kind]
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
    column = model.name
    rows, pagination = page_data(db, search_query(query, q, column).order_by(model.created_at.desc()), page, page_size)
    # stage 48-1：管理端资产目录作业行改走 job_summaries 批量汇总（47-4 残留）：
    # 循环前一次取齐本页作业的执行记录与演示标记，行内不再逐行调 job_summary
    # （每行取执行记录 + 节点判定）；工作空间/负责人等按行查询不动；值与单行
    # 汇总一致（job_summary 内部按需算 is_mock 的口径不变）。
    summaries = {}
    if kind == "jobs":
        summaries = {summary["id"]: summary for summary in
                     job_summaries(db, [db.get(Job, row["id"]) for row in rows])}
    for row in rows:
        if kind == "jobs":
            row.update(summaries[row["id"]])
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


def _audit_rows(db, events):
    """审计事件行补 workspace_name / actor_name；审计列表与导出共用。

    stage 33-4：列表行不再带 details——32-5 给 storage.reconcile 事件记的
    失败清单只供 latest-failures 专用接口读回，列表页（管理端审计列表、
    工作空间审计列表、动态）不展示也不需要；details 可能很大（失败文件
    清单），每行都带会白白放大列表响应。导出 CSV 用固定列，本就取不到
    details，不受影响。
    stage 54-3：例外只放一个派生数——partial 的 audit.export 事件在行上
    带 exported_rows（由 details 读出），供管理端审计列表“结果”列追加
    “（已导出 N 行）”；details 本身仍不进列表行，非 partial 事件与缺字段
    的行不带该键。"""
    rows = []
    for event in events:
        row = serialize(event, exclude=("details",))
        workspace = db.get(Workspace, row['workspace_id']) if row.get('workspace_id') else None
        owner = db.get(User, row.get('actor_id')) if row.get('actor_id') else None
        row.update(workspace_name=workspace.name if workspace else '全平台', actor_name=owner.display_name if owner else '—')
        if event.action == 'audit.export' and event.result == 'partial' and isinstance(event.details, dict):
            exported = event.details.get('exported_rows')
            if type(exported) is int and exported >= 0:
                row['exported_rows'] = exported
        rows.append(row)
    return rows


def encode_audit_cursor(created_at, event_id):
    """把游标 (created_at, id) 编成不透明字符串：ISO 时间 + "|" + 事件 id，再
    base64url 编码；只在服务端编解码，前端只当不透明字符串往返。"""
    return base64.urlsafe_b64encode(f"{aware(created_at).isoformat()}|{event_id}".encode()).decode()


def decode_audit_cursor(value):
    """解码游标字符串，格式不对（解码失败、缺分隔符、时间非法、id 为空）时 422。"""
    try:
        raw = base64.urlsafe_b64decode(value.encode()).decode()
        created_raw, event_id = raw.split("|", 1)
        created_at = datetime.fromisoformat(created_raw)
    except (ValueError, binascii.Error, UnicodeDecodeError):
        raise Problem(422, "VALIDATION_ERROR", "游标格式不正确")
    if not event_id:
        raise Problem(422, "VALIDATION_ERROR", "游标格式不正确")
    return created_at, event_id


def audit_catalog_page(db, q, space, status, filters, cursor=None, page=1, page_size=20):
    """游标分页取一页审计事件（stage 31-2，29-5 残留）：与 audit_export_page 同一
    筛选口径（空间 / 对象类型 / 操作代码 / 日期范围 / 关键词 / 结果状态）与同一
    排序 (created_at DESC, id ASC)，游标为上页末条的 (created_at, id)。

    不再用偏移分页：列表中途如有新审计事件写入，偏移分页会在页边界重复或漏行；
    游标只取上页末条之后的行，新事件落在游标之前不重取、落在游标之后按序出现。
    多取一条判断 has_more，next_cursor 为本页末条游标；pagination 为
    {page, page_size, next_cursor, has_more}，不含 total——游标分页不做全量计数。
    page 只作前端显示的页码，不参与取数。"""
    query = select(AuditEvent)
    if space:
        query = query.where(AuditEvent.workspace_id == space)
    query = filter_catalog(query, AuditEvent, 'audit', filters)
    if status:
        query = query.where(AuditEvent.result == status)
    if cursor is not None:
        created_at, event_id = decode_audit_cursor(cursor)
        query = query.where(or_(AuditEvent.created_at < created_at,
            and_(AuditEvent.created_at == created_at, AuditEvent.id > event_id)))
    query = search_query(query, q, AuditEvent.action).order_by(AuditEvent.created_at.desc(), AuditEvent.id.asc())
    events = db.scalars(query.limit(page_size + 1)).all()
    has_more = len(events) > page_size
    events = events[:page_size]
    rows = _audit_rows(db, events)
    next_cursor = encode_audit_cursor(events[-1].created_at, events[-1].id) if has_more and events else None
    return rows, {"page": page, "page_size": page_size, "next_cursor": next_cursor, "has_more": has_more}


def audit_workspace_page(db, workspace_id, cursor=None, page=1, page_size=20):
    """游标分页取一页工作空间审计事件（stage 34-1，31-2 残留）：与管理端目录
    审计（audit_catalog_page）同一口径——排序固定 (created_at DESC, id ASC)，
    游标为上页末条的 (created_at, id)，不透明字符串往返；pagination 为
    {page, page_size, next_cursor, has_more}，不含 total。

    原先走偏移分页的 page_data（(created_at, id) 升序）：列表翻页中途如有新
    审计事件写入，偏移分页会在页边界重复或漏行；游标只取上页末条之后的行。
    行经 _audit_rows 序列化，仍不带 details（33-4 口径）。page 只作前端
    显示的页码，不参与取数。"""
    query = select(AuditEvent).where(AuditEvent.workspace_id == workspace_id)
    if cursor is not None:
        created_at, event_id = decode_audit_cursor(cursor)
        query = query.where(or_(AuditEvent.created_at < created_at,
            and_(AuditEvent.created_at == created_at, AuditEvent.id > event_id)))
    query = query.order_by(AuditEvent.created_at.desc(), AuditEvent.id.asc())
    events = db.scalars(query.limit(page_size + 1)).all()
    has_more = len(events) > page_size
    events = events[:page_size]
    rows = _audit_rows(db, events)
    next_cursor = encode_audit_cursor(events[-1].created_at, events[-1].id) if has_more and events else None
    return rows, {"page": page, "page_size": page_size, "next_cursor": next_cursor, "has_more": has_more}


def _audit_export_query(db, q, space, status, filters):
    """审计导出基础查询（stage 35-2）：与 audit_catalog_page 同一筛选口径
    （空间 / 对象类型 / 操作代码 / 日期范围 / 关键词 / 结果状态），供
    audit_export_page 与 audit_export_upper_bound 共用。"""
    query = select(AuditEvent)
    if space:
        query = query.where(AuditEvent.workspace_id == space)
    query = filter_catalog(query, AuditEvent, 'audit', filters)
    if status:
        query = query.where(AuditEvent.result == status)
    return search_query(query, q, AuditEvent.action)


def audit_export_upper_bound(db, q, space, status, filters):
    """导出快照上界（stage 35-2）：与 audit_export_page 同一筛选口径，取
    (created_at, id) 按升序最大的那条事件；无匹配事件时返回 None。
    游标循环只导出不超出该上界的行，本次文件即为导出起步时刻的一致快照：
    起步后写入的新事件（created_at 更新，或同时间戳且 id 更大）不进入本次文件。
    created_at 由服务端写入时默认取当前时间，生产上新事件只会落在上界之后。
    精确边界（stage 36-2 钉测试）：快照仅对服务端写入时间戳的事件精确；
    同时间戳且 id 小于上界 id、或显式回填旧时间戳的中途写入，(created_at, id)
    不超出上界，仍会进入本次文件——AuditEvent.id 为随机值，表上无单调序列列可区分。"""
    event = db.scalars(_audit_export_query(db, q, space, status, filters)
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(1)).first()
    return (event.created_at, event.id) if event else None


def audit_export_page(db, q, space, status, filters, cursor=None, page_size=1000, upper_bound=None):
    """游标分页取一页审计事件（stage 29-5，供审计导出流式输出使用）：与 audit_catalog_page
    同一筛选口径（空间 / 对象类型 / 操作代码 / 日期范围 / 关键词 / 结果状态），
    排序固定为 (created_at DESC, id ASC)，游标为上页末条的 (created_at, id)。

    不再用偏移分页：导出中途如有新审计事件写入，偏移分页会在页边界重复或漏行；
    游标只取上页末条之后的行，新事件落在游标之前不重取、落在游标之后按序出现。
    upper_bound（stage 35-2，audit_export_upper_bound 取到的快照上界）进一步
    把取数范围收敛到起步时刻的一致快照：只导出不超出上界的行，同时间戳且
    id 大于上界 id 的中途写入事件也不进入本次文件。
    返回 (rows, next_cursor)，取不满一页时 next_cursor 为 None，表示已到末尾。
    行内同样补 workspace_name / actor_name，与审计列表行形状一致。"""
    query = _audit_export_query(db, q, space, status, filters)
    if cursor is not None:
        created_at, event_id = cursor
        query = query.where(or_(AuditEvent.created_at < created_at,
            and_(AuditEvent.created_at == created_at, AuditEvent.id > event_id)))
    if upper_bound is not None:
        bound_at, bound_id = upper_bound
        query = query.where(or_(AuditEvent.created_at < bound_at,
            and_(AuditEvent.created_at == bound_at, AuditEvent.id <= bound_id)))
    query = query.order_by(AuditEvent.created_at.desc(), AuditEvent.id.asc())
    events = db.scalars(query.limit(page_size)).all()
    rows = _audit_rows(db, events)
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
