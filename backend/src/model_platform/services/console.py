"""完整控制台的只读汇总，所有查询保持空间与读取权限边界。"""
from sqlalchemy import func, select

from ..administration_models import WorkspaceJoinRequest
from ..data_models import AnnotationBatch
from ..database import aware
from ..errors import Problem
from ..job_models import Execution, Job, Project
from ..models import AuditEvent, Dataset, DatasetVersion, Membership, ModelAsset, ModelVersion, User, Workspace
from ..permissions import effective_policy, workspace_access
from .common import page_data, search_query, serialize
from .compute_views import resource_summary
from .job_stall import stall_info, stall_info_map
from .jobs import job_is_mock, job_mock_flags


# Stage 56-2 工作台总览页重做：概览除原有计数外再带训练作业总数与失败数
#（统计卡片行四项：训练作业 / 在线节点 / 训练中 / 失败），以及节点健康摘要
#（复用资源页同一 resource_summary 口径：节点在线/总数与 CPU/GPU 设备占用）。
# 节点摘要只在调用方有 resources.read 权限且传了 settings 时才给（与
# /resources 列表同一权限口径）；无权限或 settings 缺失时为 None，前端不渲染该区块。
def overview(db, actor, workspace_id, settings=None):
    space = db.get(Workspace, workspace_id)
    if space is None or (not actor.is_admin and not db.get(Membership, (workspace_id, actor.id))):
        raise Problem(404, "NOT_FOUND", "工作空间不存在")
    actions, _ = effective_policy(db, actor)
    counts = {key: None for key in ("projects", "queued", "active", "succeeded", "datasets", "models", "jobs", "failed")}
    recent, activity = [], []
    if "training.read" in actions:
        counts["projects"] = db.scalar(select(func.count()).select_from(Project).where(Project.workspace_id == workspace_id))
        status_counts = dict(db.execute(select(Job.status, func.count()).where(Job.workspace_id == workspace_id, Job.kind == "train").group_by(Job.status)).all())
        counts.update(queued=status_counts.get("queued", 0), active=sum(status_counts.get(key, 0) for key in ("preparing", "running", "stopping")), succeeded=status_counts.get("succeeded", 0),
                      jobs=sum(status_counts.values()), failed=status_counts.get("failed", 0))
        recent = job_summaries(db, db.scalars(select(Job).where(Job.workspace_id == workspace_id, Job.kind == "train").order_by(Job.created_at.desc(), Job.id.desc()).limit(6)))
    if "datasets.read" in actions:
        counts["datasets"] = db.scalar(select(func.count(func.distinct(Dataset.id))).join(DatasetVersion, DatasetVersion.dataset_id == Dataset.id).where(Dataset.workspace_id == workspace_id, DatasetVersion.status == "available"))
    if "models.read" in actions:
        counts["models"] = db.scalar(select(func.count()).select_from(ModelAsset).where(ModelAsset.workspace_id == workspace_id))
    if "audit.read" in actions:
        for event, name in db.execute(select(AuditEvent, User.display_name).join(User, User.id == AuditEvent.actor_id).where(AuditEvent.workspace_id == workspace_id).order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(6)):
            # stage 33-4：动态行不再带 details（与审计列表同一口径）。
            activity.append({**serialize(event, exclude=("details",)), "actor_name": name})
    pending = []
    if "members.manage" in actions:
        join_cnt = db.scalar(select(func.count()).select_from(WorkspaceJoinRequest).where(WorkspaceJoinRequest.workspace_id == workspace_id, WorkspaceJoinRequest.status == "pending")) or 0
        if join_cnt:
            pending.append({"key": "join_requests", "label": "待审批加入申请", "count": join_cnt, "href": "/space"})
    if "datasets.read" in actions:
        ann_cnt = db.scalar(select(func.count()).select_from(AnnotationBatch).where(AnnotationBatch.workspace_id == workspace_id, AnnotationBatch.status == "open")) or 0
        if ann_cnt:
            pending.append({"key": "annotation_batches", "label": "进行中标注批次", "count": ann_cnt, "href": "/annotation"})
    if "training.read" in actions:
        failed_cnt = db.scalar(select(func.count()).select_from(Job).where(Job.workspace_id == workspace_id, Job.kind == "train", Job.status == "failed")) or 0
        if failed_cnt:
            pending.append({"key": "failed_jobs", "label": "失败训练任务", "count": failed_cnt, "href": "/runs?status=failed"})
    nodes = resource_summary(db, settings, workspace_id) if "resources.read" in actions and settings is not None else None
    return {"counts": counts, "recent_jobs": recent, "activity": activity, "pending_items": pending, "nodes": nodes}


def my_jobs(db, actor, workspace_id, page, page_size):
    space = db.get(Workspace, workspace_id)
    if space is None or (not actor.is_admin and not db.get(Membership, (workspace_id, actor.id))):
        raise Problem(404, "NOT_FOUND", "工作空间不存在")
    actions, _ = effective_policy(db, actor)
    allowed_kinds = (["train", "evaluate"] if "training.read" in actions else []) + (["service"] if "services.read" in actions else [])
    if not allowed_kinds:
        return [], {"page": page, "page_size": page_size, "total": 0}
    query = select(Job).where(Job.workspace_id == workspace_id, Job.created_by == actor.id, Job.kind.in_(allowed_kinds)).order_by(Job.created_at.desc(), Job.id.desc())
    rows, pagination = page_data(db, query, page, page_size)
    return job_summaries(db, [db.get(Job, row["id"]) for row in rows]), pagination


def job_summary(db, job, execution=None, is_mock=None, stall=None):
    version = db.get(ModelVersion, job.model_version_id)
    model = db.get(ModelAsset, version.model_id) if version else None
    dataset_version = db.get(DatasetVersion, job.dataset_version_id) if job.dataset_version_id else None
    dataset = db.get(Dataset, dataset_version.dataset_id) if dataset_version else None
    # 工作台耗时列用：执行起止时间来自 executions 表，无执行记录时为 None。
    # 调用方可预取 execution 与 is_mock 传进来（列表批量汇总），避免每行多查；
    # 未传时按需取执行记录并走 job_is_mock 单行判定（46-1 口径），结果一致。
    if execution is None:
        execution = db.scalar(select(Execution).where(Execution.job_id == job.id))
    started_at = execution.started_at if execution else None
    finished_at = execution.finished_at if execution else None
    if is_mock is None:
        is_mock = job_is_mock(db, job, execution)
    # 57-7：停滞信息只对运行中训练作业有值，其余为 None；调用方传了批量
    # 预取结果时直接用，不再逐行查事件（列表批量汇总见 job_summaries）。
    # 60-1：单行 stall_info 同样走 SQL（last_progress_sql/stalled_sql），
    # 与列表批量及 stalled 筛选三路口径统一。
    if stall is None:
        stall = stall_info(db, job)
    return {**serialize(job, exclude={"artifact_key"}), "model_name": model.name if model else None,
            "model_version": version.version if version else None, "task_type": model.task_type if model else None,
            "dataset_name": dataset.name if dataset else None, "dataset_number": dataset_version.number if dataset_version else None,
            "started_at": aware(started_at).isoformat() if started_at else None,
            "finished_at": aware(finished_at).isoformat() if finished_at else None,
            "is_mock": is_mock, "stall": stall}


def job_summaries(db, jobs):
    """列表批量汇总：一批作业一次取齐执行记录与演示标记（job_mock_flags），
    再逐行调 job_summary（行内模型/数据集查询仍按原口径）；单行汇总仍走
    job_summary（内部按需算 is_mock），两者结果一致。"""
    jobs = list(jobs)
    if not jobs:
        return []
    executions = {}
    for execution in db.scalars(select(Execution).where(Execution.job_id.in_([job.id for job in jobs]))):
        executions.setdefault(execution.job_id, execution)
    flags = job_mock_flags(db, jobs, executions)
    stalls = stall_info_map(db, jobs)
    return [job_summary(db, job, execution=executions.get(job.id), is_mock=flags[job.id], stall=stalls.get(job.id)) for job in jobs]


def category_condition(category):
    if category == "trained":
        return ModelVersion.source_ref.startswith("artifact://", autoescape=True)
    if category == "network":
        return ModelVersion.source_ref.startswith("builtin://", autoescape=True)
    if category == "prebuilt":
        return ~ModelVersion.source_ref.startswith("artifact://", autoescape=True) & ~ModelVersion.source_ref.startswith("builtin://", autoescape=True)
    return None


def model_catalog(db, actor, workspace_id, q, task_type, category, page, page_size, status='all'):
    workspace_access(db, actor, workspace_id, "models.read")
    query = select(ModelAsset).where(ModelAsset.workspace_id == workspace_id)
    if status != 'all':
        query = query.where(ModelAsset.archived.is_(status == 'archived'))
    if task_type:
        query = query.where(ModelAsset.task_type == task_type)
    condition = category_condition(category)
    if condition is not None:
        query = query.where(ModelAsset.id.in_(select(ModelVersion.model_id).where(condition)))
    rows, pagination = page_data(db, search_query(query, q, ModelAsset.name).order_by(ModelAsset.created_at.desc()), page, page_size)
    ids = [row["id"] for row in rows]
    versions = select(ModelVersion).where(ModelVersion.model_id.in_(ids)).order_by(ModelVersion.created_at.desc(), ModelVersion.id.desc())
    if condition is not None:
        versions = versions.where(condition)
    latest = {}
    for version in db.scalars(versions):
        latest.setdefault(version.model_id, version)
    for row in rows:
        version = latest.get(row["id"])
        source = version.source_ref if version else row["source_ref"]
        row["category"] = "trained" if source.startswith("artifact://") else "network" if source.startswith("builtin://") else "prebuilt"
        row["latest_version"] = serialize(version) if version else None
        source_job = db.scalar(select(Job).where(Job.output_model_version_id == version.id)) if version and source.startswith("artifact://") else None
        row["source_job_id"] = source_job.id if source_job else None
        row["result"] = source_job.result if source_job and "training.read" in effective_policy(db, actor)[0] else {}
    return rows, pagination


def dataset_catalog(db, actor, workspace_id, q, task_type, page, page_size, status='all', version_status=None):
    workspace_access(db, actor, workspace_id, "datasets.read")
    query = select(Dataset).where(Dataset.workspace_id == workspace_id)
    if status != 'all':
        query = query.where(Dataset.archived.is_(status == 'archived'))
    if version_status:
        latest_status = select(DatasetVersion.status).where(DatasetVersion.dataset_id == Dataset.id).order_by(DatasetVersion.number.desc()).limit(1).scalar_subquery()
        query = query.where(latest_status.is_(None) if version_status == 'unversioned' else latest_status == version_status)
    if task_type:
        query = query.where(Dataset.task_type == task_type)
    rows, pagination = page_data(db, search_query(query, q, Dataset.name).order_by(Dataset.created_at.desc()), page, page_size)
    latest = {}
    for version in db.scalars(select(DatasetVersion).where(DatasetVersion.dataset_id.in_([row["id"] for row in rows])).order_by(DatasetVersion.number.desc())):
        latest.setdefault(version.dataset_id, serialize(version))
    return [{**row, "latest_version": latest.get(row["id"])} for row in rows], pagination


def project_catalog(db, actor, workspace_id, q, page, page_size, status='all'):
    workspace_access(db, actor, workspace_id, "training.read")
    query = select(Project).where(Project.workspace_id == workspace_id)
    if status != 'all':
        query = query.where(Project.archived.is_(status == 'archived'))
    rows, pagination = page_data(db, search_query(query, q, Project.name).order_by(Project.created_at.desc()), page, page_size)
    return project_rows(db, rows), pagination


def project_rows(db, rows):
    groups = {row["id"]: [] for row in rows}
    for job in db.scalars(select(Job).where(Job.project_id.in_(groups), Job.kind == "train").order_by(Job.created_at.desc(), Job.id.desc())):
        groups[job.project_id].append(job)
    for row in rows:
        jobs = groups[row["id"]]
        completed = [item for item in jobs if item.status == "succeeded" and isinstance(item.result.get("accuracy"), (float, int))]
        row.update(job_count=len(jobs), active_count=sum(item.status in {"queued", "preparing", "running", "stopping"} for item in jobs),
                   latest_job=job_summary(db, jobs[0]) if jobs else None,
                   best_accuracy=max((item.result["accuracy"] for item in completed), default=None))
    return rows
