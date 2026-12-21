from datetime import timedelta

from sqlalchemy import and_, func, or_, select, update

from ..compute_models import ComputeDevice, ComputeNode
from ..administration_models import PlatformSetting
from ..database import new_id, utcnow
from ..errors import Problem
from ..governance_models import DevicePolicy
from ..job_models import Execution, Job, Project, ServiceCall
from ..models import User
from ..permissions import require_training_type, workspace_access
from .call_lifecycle import finish_call
from .common import audit, commit
from .compute import lock_node
from .jobs import ACTIVE, action_for, personal_capacity_available
from .budgets import allocation_allowed, lock_group, workspace_allocation_allowed
from .resource_policies import device_allowed, device_fits, node_accepts_tasks, purpose_matches, runtime_fits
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
    mock_mode = bool((node.inventory or {}).get("is_mock"))
    query = (select(Job).where(Job.workspace_id == node.workspace_id, Job.status == "queued",
             Job.mock.is_(mock_mode),
             or_(Job.node_id.is_(None), Job.node_id == node.id),
             or_(Job.device_id.is_(None), Job.device_id.in_([device.id for device, _ in devices])),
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


FAIR_WINDOW = 1024


def fair_candidates(db, candidates, mock=False):
    """同优先级在有界窗口内优先分配给当前活跃任务较少的用户，再按创建时间排序。"""
    iterator = iter(candidates)
    buffered = []
    for _ in range(FAIR_WINDOW):
        try:
            buffered.append(next(iterator))
        except StopIteration:
            break
    if not buffered:
        return
    user_ids = {job.created_by for job in buffered}
    active = dict(db.execute(select(Job.created_by, func.count()).where(
        Job.created_by.in_(user_ids), Job.status.in_(ACTIVE), Job.mock.is_(mock)).group_by(Job.created_by)).all())
    for priority in sorted({job.priority for job in buffered}, reverse=True):
        same_priority = [job for job in buffered if job.priority == priority]
        same_priority.sort(key=lambda job: (active.get(job.created_by, 0), job.created_at, job.id))
        yield from same_priority
    yield from iterator


def occupied_sibling_gpus(db, node):
    """Workers on one known host can advertise the same physical NVIDIA device."""
    inventory = node.inventory or {}
    host_id = inventory.get("host_id")
    if not host_id or inventory.get("is_mock"):
        return set()
    return set(db.scalars(select(ComputeDevice.hardware_id).join(ComputeNode)
        .where(ComputeNode.id != node.id, ComputeNode.inventory["host_id"].as_string() == host_id,
            func.coalesce(ComputeNode.inventory["is_mock"].as_boolean(), False).is_(False),
            ComputeDevice.kind == "cuda", ComputeDevice.reserved_execution_id.is_not(None))))


def reserved_inference_active(db):
    return db.scalar(select(func.count()).select_from(Execution)
        .join(Job, Job.id == Execution.job_id)
        .join(ComputeDevice, ComputeDevice.id == Execution.device_id)
        .join(DevicePolicy, DevicePolicy.id == ComputeDevice.id)
        .where(Execution.finished_at.is_(None), Job.kind == "service",
               Job.mock.is_(False),
               DevicePolicy.value["purpose"].as_string() == "inference")) or 0


def try_preempt(db, node, settings):
    """节点满载时，让更高优先级的训练任务请求停止低优先级可抢占训练。"""
    if (node.inventory or {}).get("is_mock"):
        return False
    runtime = node.inventory.get("runtime", {})
    if runtime.get("execution_contract_version", 0) < 1:
        return False
    db.execute(update(PlatformSetting).where(PlatformSetting.id == "platform")
        .values(revision=PlatformSetting.revision).execution_options(synchronize_session=False))
    rows = db.execute(select(ComputeDevice, DevicePolicy.value)
        .outerjoin(DevicePolicy, DevicePolicy.id == ComputeDevice.id)
        .where(ComputeDevice.node_id == node.id, ComputeDevice.present.is_(True)).order_by(ComputeDevice.id)).all()
    devices = [(item, rule or {}) for item, rule in rows if (rule or {}).get("enabled", True)
               and (item.kind != "cuda" or runtime.get("cuda_available"))]
    if not devices:
        return False
    victims = []
    for execution in db.scalars(select(Execution).where(
            Execution.node_id == node.id, Execution.finished_at.is_(None))):
        job = db.get(Job, execution.job_id)
        device = db.get(ComputeDevice, execution.device_id)
        if not job or not device or job.kind != "train" or job.status not in {"preparing", "running"}:
            continue
        if job.mock:
            continue
        if job.preempted_by or not (job.config or {}).get("preemptible"):
            continue
        rule = next((rule for item, rule in devices if item.id == device.id), None)
        if rule is not None:
            victims.append((job, device, rule))
    if not victims:
        return False
    for candidate in candidates_for_node(db, node, runtime, devices):
        if candidate.kind != "train" or candidate.gpu_count != 1 or candidate.mock or not runtime_fits(candidate, runtime):
            continue
        actor = db.get(User, candidate.created_by)
        if not actor or not actor.active:
            continue
        try:
            workspace_access(db, actor, candidate.workspace_id, action_for(candidate.kind, True))
        except Problem:
            continue
        if (not personal_capacity_available(db, actor, candidate.device_kind, candidate.workspace_id)
                or not allocation_allowed(db, actor, candidate.device_kind)
                or not workspace_allocation_allowed(db, candidate.workspace_id, candidate.device_kind)):
            continue
        try:
            require_training_type(db, actor, (candidate.snapshot or {}).get("task_type"))
        except Problem:
            continue
        possible = []
        for job, device, rule in victims:
            if (job.priority >= candidate.priority or job.device_kind != candidate.device_kind
                    or (candidate.device_id and candidate.device_id != device.id)):
                continue
            if not device_fits(candidate, device, runtime) or not device_allowed(rule, actor, candidate.kind):
                continue
            possible.append(job)
        if not possible:
            continue
        victim = sorted(possible, key=lambda job: (job.priority, job.created_at, job.id))[0]
        changed = db.execute(update(Job).where(
            Job.id == victim.id, Job.status.in_(("preparing", "running")), Job.preempted_by.is_(None),
        ).values(
            status="stopping", preempted_by=candidate.id,
            error="被高优先级任务抢占，结束后将重新排队", revision=Job.revision + 1,
        ).execution_options(synchronize_session=False))
        if changed.rowcount:
            audit(db, actor, "jobs.preempt", victim.id, victim.workspace_id)
            return True
    return False


def assignment(db, execution):
    job = db.get(Job, execution.job_id)
    devices = db.scalars(select(ComputeDevice).where(
        ComputeDevice.reserved_execution_id.startswith(execution.id, autoescape=True)).order_by(ComputeDevice.id)).all()
    device = next((item for item in devices if item.id == execution.device_id), None) or db.get(ComputeDevice, execution.device_id)
    return {"execution_id": execution.id, "job_id": job.id, "kind": job.kind,
            "snapshot": job.snapshot, "device": {"kind": device.kind, "hardware_id": device.hardware_id},
            "devices": [{"kind": item.kind, "hardware_id": item.hardware_id} for item in devices],
            "event_seq": execution.event_seq}


def reclaim_expired_leases(db, node_id=None, protected=()):
    """回收租约已超时的未结案执行，保留 Worker 上报仍活跃的执行。"""
    now = utcnow()
    query = select(Execution).where(Execution.finished_at.is_(None), Execution.lease_until < now)
    if node_id is not None:
        query = query.where(Execution.node_id == node_id)
    protected = set(protected or ())
    expired = [execution for execution in db.scalars(query).all() if execution.id not in protected]
    if not expired:
        return 0
    reclaimed = 0
    for execution in expired:
        res = db.execute(
            update(Execution)
            .where(Execution.id == execution.id, Execution.finished_at.is_(None))
            .values(status="failed", finished_at=now)
            .execution_options(synchronize_session=False)
        )
        if not res.rowcount:
            continue
        reclaimed += 1
        db.execute(
            update(Job)
            .where(Job.id == execution.job_id, Job.status.in_(ACTIVE))
            .values(
                status="failed",
                error="执行租约超时，Worker 已失联",
                revision=Job.revision + 1,
            )
            .execution_options(synchronize_session=False)
        )
        db.execute(
            update(ComputeDevice)
            .where(ComputeDevice.reserved_execution_id.startswith(execution.id, autoescape=True))
            .values(reserved_execution_id=None)
            .execution_options(synchronize_session=False)
        )
        job = db.get(Job, execution.job_id)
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
    known = set(known or ())
    if reclaim_expired_leases(db, node.id, protected=known):
        # 回收提交会释放节点行锁，继续领取前必须重新锁住节点，避免并发绕过槽位上限。
        lock_node(db, node)
    outstanding = db.scalars(select(Execution).where(Execution.node_id == node.id, Execution.finished_at.is_(None))).all()
    for execution in outstanding:
        if execution.id not in known:
            job = db.get(Job, execution.job_id)
            if job and job.status in {"preparing", "running", "ready", "stopping"}:
                return {**assignment(db, execution), "redelivered": True}
    if not node_accepts_tasks(node, settings):
        return None
    if len(outstanding) >= node.slots:
        try_preempt(db, node, settings)
        db.commit()
        return None
    if node.inventory.get('runtime', {}).get('execution_contract_version', 0) < 1:
        return None
    # 全局策略行串行保护跨节点的总并发上限。
    db.execute(update(PlatformSetting).where(PlatformSetting.id == "platform").values(revision=PlatformSetting.revision))
    from .platform_settings import platform_config
    config = platform_config(db)
    mock_node = bool((node.inventory or {}).get("is_mock"))
    active_jobs = db.scalar(select(func.count()).select_from(Job).where(Job.status.in_(ACTIVE), Job.mock.is_(False)))
    runtime = node.inventory.get("runtime", {})
    rows = db.execute(select(ComputeDevice, DevicePolicy.value)
        .outerjoin(DevicePolicy, DevicePolicy.id == ComputeDevice.id)
        .where(ComputeDevice.node_id == node.id, ComputeDevice.present.is_(True),
               ComputeDevice.reserved_execution_id.is_(None)).order_by(ComputeDevice.id))
    devices = [(item, rule or {}) for item, rule in rows if (rule or {}).get("enabled", True)
               and (item.kind != "cuda" or runtime.get("cuda_available"))]
    # The global policy row is already locked, so a different worker on the
    # same physical host cannot reserve the same GPU concurrently.
    sibling_gpus = occupied_sibling_gpus(db, node)
    devices = [(device, rule) for device, rule in devices if device.hardware_id not in sibling_gpus]
    actors = {}
    capacities = {}
    reserved_services = None
    for job in fair_candidates(db, candidates_for_node(db, node, runtime, devices), mock=mock_node):
        if not mock_node and job.kind != "service" and active_jobs >= config.global_concurrent_jobs:
            continue
        if not mock_node and job.gpu_count != 1:
            continue
        if not runtime_fits(job, runtime):
            continue
        # 同一用户跨节点领取串行核验，避免两个节点同时突破并发额度。
        if job.created_by not in actors:
            db.execute(update(User).where(User.id == job.created_by).values(revision=User.revision).execution_options(synchronize_session=False))
            actor = db.get(User, job.created_by); db.refresh(actor)
            actors[job.created_by] = actor
        actor = actors[job.created_by]
        try:
            if not actor.active:
                continue
            if not job.mock and job.kind != "service":
                capacity_key = (job.created_by, job.device_kind, job.workspace_id)
                if capacity_key not in capacities:
                    capacities[capacity_key] = personal_capacity_available(db, actor, job.device_kind, job.workspace_id)
                if not capacities[capacity_key]:
                    continue
                # 先锁定并刷新组，再核验继承权限/额度，避免沿用调整前的配置。
                if not allocation_allowed(db, actor, job.device_kind):
                    continue
            if job.mock:
                lock_group(db, actor.group_id)
            workspace_access(db, actor, job.workspace_id, action_for(job.kind, True))
            if job.kind == "train":
                require_training_type(db, actor, (job.snapshot or {}).get("task_type"))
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
        selected = None
        dedicated_inference = False
        selected_devices = []
        if job.mock:
            matching = [(item, rule) for item, rule in devices
                        if device_fits(job, item, runtime) and device_allowed(rule, actor, job.kind)]
            if len(matching) < job.gpu_count:
                continue
            selected_devices = [item for item, _ in matching[:job.gpu_count]]
        else:
            for item, rule in devices:
                if job.device_id and item.id != job.device_id:
                    continue
                if not device_fits(job, item, runtime) or not device_allowed(rule, actor, job.kind):
                    continue
                if job.kind == "service" and rule.get("purpose", "shared") == "inference":
                    if reserved_services is None:
                        reserved_services = reserved_inference_active(db)
                    if reserved_services >= config.inference_reserved_jobs:
                        continue
                    selected = (item, rule)
                    dedicated_inference = True
                    break
                selected = (item, rule)
                break
            if selected is None:
                continue
            selected_devices = [selected[0]]
        device = selected_devices[0]
        if not job.mock and not dedicated_inference:
            if active_jobs >= config.global_concurrent_jobs:
                continue
            if job.kind == "service":
                capacity_key = (job.created_by, job.device_kind, job.workspace_id)
                if capacity_key not in capacities:
                    capacities[capacity_key] = personal_capacity_available(db, actor, job.device_kind, job.workspace_id)
                if not capacities[capacity_key]:
                    continue
                if not allocation_allowed(db, actor, job.device_kind):
                    continue
            if not workspace_allocation_allowed(db, job.workspace_id, job.device_kind):
                continue
        result = db.execute(update(Job).where(Job.id == job.id, Job.status == "queued").values(status="preparing", revision=Job.revision + 1).execution_options(synchronize_session=False))
        if not result.rowcount:
            continue
        execution = Execution(id=new_id("exe"), job_id=job.id, node_id=node.id, device_id=device.id,
                              group_id=(None if job.mock else actor.group_id),
                              lease_until=utcnow() + timedelta(seconds=30))
        for index, selected_device in enumerate(selected_devices):
            token = execution.id if index == 0 else f"{execution.id}m{index}"
            result = db.execute(update(ComputeDevice).where(ComputeDevice.id == selected_device.id, ComputeDevice.reserved_execution_id.is_(None)).values(reserved_execution_id=token))
            if not result.rowcount:
                db.rollback(); return None
        db.add(execution); commit(db); db.refresh(job)
        return assignment(db, execution)
    try_preempt(db, node, settings)
    db.commit()
    return None
