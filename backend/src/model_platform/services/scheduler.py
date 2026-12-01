from datetime import timedelta

from sqlalchemy import and_, func, or_, select, update

from ..compute_models import ComputeDevice
from ..administration_models import PlatformSetting
from ..database import new_id, utcnow
from ..errors import Problem
from ..governance_models import DevicePolicy
from ..job_models import Execution, Job, Project, ServiceCall
from ..models import User
from ..permissions import workspace_access
from .call_lifecycle import finish_call
from .common import commit
from .compute import lock_node
from .jobs import ACTIVE, action_for, personal_capacity_available
from .budgets import allocation_allowed, workspace_allocation_allowed
from .resource_policies import device_allowed, device_fits, node_accepts_tasks, node_is_mock, purpose_matches, runtime_fits
from .asset_lifecycle import ensure_active, lock_active

CLAIM_BATCH = 64
QUEUE_KINDS = ("train", "evaluate", "service")


def candidates_for_node(db, node, runtime, devices):
    trainers = runtime.get("trainers", ())
    if not trainers:
        return
    capacities = {}
    for device, rule in devices:
        for kind in QUEUE_KINDS:
            if purpose_matches(rule.get("purpose", "shared"), kind):
                key = kind, device.kind
                capacities[key] = max(capacities.get(key, 0), device.memory_mb)
    if not capacities:
        return
    possible = [and_(Job.kind == kind, Job.device_kind == device_kind, Job.min_memory_mb <= memory)
                for (kind, device_kind), memory in capacities.items()]
    query = (select(Job).where(Job.workspace_id == node.workspace_id, Job.status == "queued",
             or_(Job.node_id.is_(None), Job.node_id == node.id),
             Job.snapshot["trainer_id"].as_string().in_(trainers), or_(*possible))
             .order_by(Job.priority.desc(), Job.created_at, Job.id).limit(CLAIM_BATCH))
    page = query
    while True:
        batch = db.scalars(page).all()
        yield from batch
        if len(batch) < CLAIM_BATCH:
            return
        last = batch[-1]
        page = query.where(or_(Job.priority < last.priority,
            and_(Job.priority == last.priority, Job.created_at > last.created_at),
            and_(Job.priority == last.priority, Job.created_at == last.created_at, Job.id > last.id)))


def assignment(db, execution):
    job = db.get(Job, execution.job_id)
    device = db.get(ComputeDevice, execution.device_id)
    return {"execution_id": execution.id, "job_id": job.id, "kind": job.kind,
            "snapshot": job.snapshot, "device": {"kind": device.kind, "hardware_id": device.hardware_id},
            "event_seq": execution.event_seq}


def reclaim_expired_leases(db, node_id=None):
    """回收租约已超时的未结案执行，释放设备占用与并发槽位。"""
    now = utcnow()
    query = select(Execution).where(Execution.finished_at.is_(None), Execution.lease_until < now)
    if node_id is not None:
        query = query.where(Execution.node_id == node_id)
    expired = db.scalars(query).all()
    if not expired:
        return 0
    reclaimed = 0
    for execution in expired:
        job = db.get(Job, execution.job_id)
        # 用户已要求停止的作业：Worker 失联意味着停止已无从继续执行，
        # 按用户意图以“已停止”结案，不记为失败（60-5）；其余状态仍按
        # 租约超时失败处理，避免把一次主动停止计入失败聚合。
        stopping = job is not None and job.status == "stopping"
        res = db.execute(
            update(Execution)
            .where(Execution.id == execution.id, Execution.finished_at.is_(None))
            .values(status="stopped" if stopping else "failed", finished_at=now)
            .execution_options(synchronize_session=False)
        )
        if not res.rowcount:
            continue
        reclaimed += 1
        db.execute(
            update(Job)
            .where(Job.id == execution.job_id, Job.status.in_(ACTIVE))
            .values(
                status="stopped" if stopping else "failed",
                error=None if stopping else "执行租约超时，Worker 已失联",
                revision=Job.revision + 1,
            )
            .execution_options(synchronize_session=False)
        )
        db.execute(
            update(ComputeDevice)
            .where(ComputeDevice.id == execution.device_id, ComputeDevice.reserved_execution_id == execution.id)
            .values(reserved_execution_id=None)
            .execution_options(synchronize_session=False)
        )
        if job and job.kind == "service":
            for call in db.scalars(select(ServiceCall).where(ServiceCall.job_id == job.id, ServiceCall.status == "pending")):
                finish_call(call, "failed", {"error": "执行租约超时"})
    if reclaimed:
        commit(db)
    return reclaimed


def claim(db, node, settings, known):
    lock_node(db, node)
    if not node.approved or node.revoked or not node.enabled:
        return None
    reclaim_expired_leases(db, node.id)
    outstanding = db.scalars(select(Execution).where(Execution.node_id == node.id, Execution.finished_at.is_(None))).all()
    for execution in outstanding:
        if execution.id not in known:
            job = db.get(Job, execution.job_id)
            if job and job.status in {"preparing", "running", "ready", "stopping"}:
                return {**assignment(db, execution), "redelivered": True}
    if not node_accepts_tasks(node, settings) or len(outstanding) >= node.slots:
        return None
    if node.inventory.get('runtime', {}).get('execution_contract_version', 0) < 1:
        return None
    # 全局策略行串行保护跨节点的总并发上限。
    db.execute(update(PlatformSetting).where(PlatformSetting.id == "platform").values(revision=PlatformSetting.revision))
    from .platform_settings import platform_config
    if db.scalar(select(func.count()).select_from(Job).where(Job.status.in_(ACTIVE))) >= platform_config(db).global_concurrent_jobs:
        db.commit()
        return None
    runtime = node.inventory.get("runtime", {})
    rows = db.execute(select(ComputeDevice, DevicePolicy.value)
        .outerjoin(DevicePolicy, DevicePolicy.id == ComputeDevice.id)
        .where(ComputeDevice.node_id == node.id, ComputeDevice.present.is_(True),
               ComputeDevice.reserved_execution_id.is_(None)).order_by(ComputeDevice.id)).all()
    # mock 节点只认领显式指定到本节点的 cuda 作业（50-1）：cuda 设备先进入
    # 候选清单，逐作业再按 job.node_id 把关；未指定节点的真实 cuda 作业
    # 在选设备时仍被 device_fits 的 cuda_available 门禁拦住，不会静默派给
    # mock 节点出 mock 结果。
    mock_node = node_is_mock(node, [item for item, _ in rows])
    devices = [(item, rule or {}) for item, rule in rows if (rule or {}).get("enabled", True)
               and (item.kind != "cuda" or runtime.get("cuda_available") or mock_node)]
    for job in candidates_for_node(db, node, runtime, devices):
        if not runtime_fits(job, runtime):
            continue
        # 同一用户跨节点领取串行核验，避免两个节点同时突破并发额度。
        db.execute(update(User).where(User.id == job.created_by).values(revision=User.revision).execution_options(synchronize_session=False))
        actor = db.get(User, job.created_by); db.refresh(actor)
        try:
            if not actor.active:
                continue
            # 先锁定并刷新组，再核验继承权限/额度，避免沿用调整前的配置。
            if not allocation_allowed(db, actor, job.device_kind):
                continue
            workspace_access(db, actor, job.workspace_id, action_for(job.kind, True))
            if job.project_id:
                project = db.get(Project, job.project_id)
                if not project or project.workspace_id != job.workspace_id:
                    continue
                lock_active(db, project)
            from ..models import Dataset, DatasetVersion, ModelAsset, ModelVersion
            model_version = db.get(ModelVersion, job.model_version_id)
            ensure_active(db.get(ModelAsset, model_version.model_id))
            if job.dataset_version_id:
                data_version = db.get(DatasetVersion, job.dataset_version_id)
                ensure_active(db.get(Dataset, data_version.dataset_id))
        except Problem:
            continue
        device = next((item for item, rule in devices if device_fits(
            job, item, runtime, mock_cuda_ok=mock_node and job.node_id == node.id)
                       and device_allowed(rule, actor, job.kind)), None)
        if device is None or not personal_capacity_available(db, actor, job.device_kind, job.workspace_id) or not workspace_allocation_allowed(db, job.workspace_id, job.device_kind):
            continue
        result = db.execute(update(Job).where(Job.id == job.id, Job.status == "queued").values(status="preparing", revision=Job.revision + 1).execution_options(synchronize_session=False))
        if not result.rowcount:
            continue
        execution = Execution(id=new_id("exe"), job_id=job.id, node_id=node.id, device_id=device.id, group_id=actor.group_id, lease_until=utcnow() + timedelta(seconds=30))
        result = db.execute(update(ComputeDevice).where(ComputeDevice.id == device.id, ComputeDevice.reserved_execution_id.is_(None)).values(reserved_execution_id=execution.id))
        if not result.rowcount:
            db.rollback(); return None
        db.add(execution); commit(db); db.refresh(job)
        return assignment(db, execution)
    db.commit()
    return None
