from collections import Counter
from datetime import datetime, time, timezone

from sqlalchemy import func, or_, select, and_

from ..assistant_models import AssistantRequest
from ..data_models import DataOperation
from ..database import aware, utcnow
from ..governance_models import StoredObject
from ..job_models import Execution, Job
from ..models import DatasetVersion, ModelVersion, User
from .catalog_filters import BUSINESS_ZONE, filter_catalog
from .jobs import job_mock_flags


def asset_bytes(db, kind, identifier):
    if kind == 'datasets':
        versions = select(DatasetVersion.id).where(DatasetVersion.dataset_id == identifier)
        operations = select(DataOperation.id).where(DataOperation.version_id.in_(versions))
        condition = or_(and_(StoredObject.kind == 'dataset', StoredObject.object_id.in_(versions)),
                        and_(StoredObject.kind == 'candidate', StoredObject.object_id.in_(operations)))
    else:
        versions = select(ModelVersion.id).where(ModelVersion.model_id == identifier)
        jobs = select(Job.id).where(Job.model_version_id.in_(versions))
        condition = and_(StoredObject.kind == 'artifact', StoredObject.object_id.in_(jobs))
    return db.scalar(select(func.sum(StoredObject.size_bytes)).where(condition)) or 0


def _created_range(query, model, filters):
    # 与 filter_catalog 同一套日期语义：按业务时区（Asia/Shanghai）取整天。
    filters = filters or {}
    if filters.get('created_from'):
        start = datetime.combine(filters['created_from'], time.min, BUSINESS_ZONE).astimezone(timezone.utc)
        query = query.where(model.created_at >= start)
    if filters.get('created_to'):
        end = datetime.combine(filters['created_to'], time.max, BUSINESS_ZONE).astimezone(timezone.utc)
        query = query.where(model.created_at <= end)
    return query


def _creator_ids(db, name):
    if not name:
        return None
    return select(User.id).where(func.lower(User.display_name).contains(name.lower(), autoescape=True))


def resource_totals(db, actions, space, kinds, filters=None):
    allowed = (['dataset', 'candidate'] if 'datasets.read' in actions else []) + (['artifact'] if 'models.read' in actions else [])
    files = select(func.sum(StoredObject.size_bytes)).where(StoredObject.kind.in_(allowed))
    if space:
        files = files.where(StoredObject.workspace_id == space)
    files = _created_range(files, StoredObject, filters)
    creator = _creator_ids(db, (filters or {}).get('creator'))
    if creator is not None:
        files = files.where(StoredObject.owner_id.in_(creator))
    # GPU 预留时长：开始取 started_at（started 事件未上报时回落到 created_at，
    # 即执行创建即占用设备），结束取 min(now, finished_at)，运行中执行按 now
    # 动态累加，不再只统计已结束执行。
    executions = select(Execution).join(Job).where(Job.device_kind == 'cuda', Job.kind.in_(kinds))
    if space:
        executions = executions.where(Job.workspace_id == space)
    executions = filter_catalog(executions, Job, 'jobs', filters)
    now = utcnow()
    seconds = 0
    rows = db.scalars(executions).all()
    # mock 节点上的执行不计入 GPU 预留时长：50-1 放行后 mock cuda 作业也会
    # 跑满时长，与 42-5“mock 任务不计入 GPU 预留时长”口径一致（当时只钉住
    # CPU 作业）；演示标记批量判定（46-1/47-4 口径），不逐行多查。
    jobs = db.scalars(select(Job).where(Job.id.in_([row.job_id for row in rows]))).all() if rows else []
    mock_flags = job_mock_flags(db, jobs, {row.job_id: row for row in rows})
    for row in rows:
        if mock_flags.get(row.job_id):
            continue
        start = aware(row.started_at or row.created_at)
        end = aware(row.finished_at) if row.finished_at else now
        end = min(end, now)
        duration = (end - start).total_seconds()
        if duration >= 0:
            seconds += duration
    query = select(AssistantRequest).where(AssistantRequest.confirmed_at.is_not(None))
    if space:
        query = query.where(AssistantRequest.workspace_id == space)
    query = _created_range(query, AssistantRequest, filters)
    if creator is not None:
        query = query.where(AssistantRequest.created_by.in_(creator))
    requests = db.scalars(query).all() if 'assistants.use' in actions else []
    known_tokens = [item.usage['total_tokens'] for item in requests if type(item.usage.get('total_tokens')) is int]
    return {'storage_bytes': (db.scalar(files) or 0) if allowed else None, 'gpu_reserved_seconds': round(seconds) if kinds else None,
        'confirmed_assistant_requests': len(requests) if 'assistants.use' in actions else None,
        'reported_assistant_tokens': sum(known_tokens) if known_tokens else None,
        'assistant_states': dict(Counter(item.status for item in requests))}
