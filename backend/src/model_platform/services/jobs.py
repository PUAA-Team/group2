from collections import Counter
from datetime import timedelta
import hashlib
import json

from sqlalchemy import delete, func, select, update

from ..compute_models import ComputeDevice, ComputeNode
from ..database import new_id, utcnow
from ..errors import Problem
from ..job_models import Execution, Job, JobSubmission, Project
from ..job_schemas import JobInput
from ..models import Dataset, DatasetVersion, ModelAsset, ModelVersion, User
from ..permissions import effective_policy, require_training_type, workspace_access, workspace_effective_quota
from .common import audit, commit, find_asset, revision_update, serialize
from .assets import LORA_TRAINERS, SMOLLM2_REPO, SMOLLM2_REVISION, SMOLLM2_TRAINER
from .compute import lock_node
from .dataset_files import parse_samples
from .file_storage import read_verified, resolve_key
from .asset_lifecycle import ensure_active, lock_active
from .budgets import allocation_allowed, workspace_allocation_allowed
from .platform_settings import lock_platform_settings, platform_config
from .resource_policies import configured_devices, device_allowed, device_fits, device_policy, node_accepts_tasks, purpose_matches, runtime_fits

ACTIVE = {"preparing", "running", "ready", "stopping"}
TERMINAL = {"succeeded", "failed", "stopped", "cancelled"}
QWEN_REVISION = "c1899de289a04d12100db370d81485cdf75e47ca"
BUILTINS = {
    "text-classifier-v1": "builtin://text-linear-v1", "image-classifier-v1": "builtin://tiny-cnn-v1",
    "text-cnn-v1": "builtin://tiny-text-cnn-v1", "image-depthwise-v1": "builtin://depthwise-cnn-v1",
    "image-unet-v1": "builtin://small-unet-v1", "qwen-lora-v1": "Qwen/Qwen3-0.6B", SMOLLM2_TRAINER: SMOLLM2_REPO,
}


def action_for(kind, write=False):
    return ("services" if kind == "service" else "training") + (".write" if write else ".read")


def get_job(db, actor, workspace_id, job_id, write=False):
    job = find_asset(db, Job, workspace_id, job_id)
    workspace_access(db, actor, workspace_id, action_for(job.kind, write))
    return job


def inputs(db, workspace_id, payload):
    if payload.mock:
        if payload.kind != "train":
            raise Problem(422, "MOCK_TRAIN_ONLY", "Mock 调度仅支持训练任务")
        if payload.device_kind != "cuda":
            raise Problem(422, "MOCK_CUDA_ONLY", "Mock 八卡仅支持 CUDA 设备")
    elif payload.gpu_count != 1:
        raise Problem(422, "MULTI_GPU_UNSUPPORTED", "真实多卡训练尚未支持，请使用 Mock 模式")
    version = db.get(ModelVersion, payload.model_version_id)
    model = db.get(ModelAsset, version.model_id) if version else None
    if not model or model.workspace_id != workspace_id:
        raise Problem(422, "INVALID_MODEL", "请选择本空间模型版本")
    ensure_active(model)
    if payload.config.inference is not None and (payload.kind != "service" or model.trainer_id not in LORA_TRAINERS):
        raise Problem(422, "INVALID_INFERENCE", "推理输出配置仅用于语言模型 LoRA 在线服务")
    if payload.project_id:
        lock_active(db, find_asset(db, Project, workspace_id, payload.project_id))
    if payload.node_id:
        target = find_asset(db, ComputeNode, workspace_id, payload.node_id)
        if bool((target.inventory or {}).get("is_mock")) != payload.mock:
            raise Problem(422, "NODE_MODE_MISMATCH", "真实任务和模拟任务必须使用各自类型的节点")
    data = db.get(DatasetVersion, payload.dataset_version_id) if payload.dataset_version_id else None
    dataset = db.get(Dataset, data.dataset_id) if data else None
    ensure_active(dataset)
    if payload.kind != "service" and (not dataset or dataset.workspace_id != workspace_id or dataset.task_type != model.task_type or data.status != "available"):
        raise Problem(422, "INVALID_DATASET", "请选择已标注且任务匹配的数据版本")
    if payload.kind == "train" and data.provenance.get("partition") in {"validation", "test"}:
        raise Problem(422, "EVALUATION_PARTITION", "验证集和测试集不能用于训练")
    if payload.kind != "train" and (version.status != "available" or not version.source_ref.startswith(("artifact://", "upload://"))):
        raise Problem(422, "MODEL_NOT_READY", "评估和部署需要已训练或已导入的模型版本")
    if model.trainer_id == "qwen-lora-v1" and payload.device_kind != "cuda":
        raise Problem(422, "GPU_REQUIRED", "Qwen LoRA 需要 CUDA 设备")
    return model, version, data, dataset


def requested_device(db, workspace_id, payload, *actors, lock=False):
    """Validate a pinned device for the submitting actor and eventual execution owner."""
    if not payload.device_id:
        return
    if payload.kind != "train" or payload.mock or payload.device_kind != "cuda":
        raise Problem(422, "DEVICE_REQUIRES_REAL_GPU_TRAINING", "指定显卡只用于真实 GPU 训练")
    # Scope before locking and before disclosing any hardware information.
    target = db.execute(select(ComputeNode, ComputeDevice).join(ComputeDevice, ComputeDevice.node_id == ComputeNode.id)
        .where(ComputeNode.workspace_id == workspace_id, ComputeDevice.id == payload.device_id)).first()
    if target is None:
        raise Problem(404, "NOT_FOUND", "本空间未找到指定显卡")
    node, device = target
    if lock:
        lock_node(db, node)
        db.refresh(device)
    if (node.workspace_id != workspace_id or device.node_id != node.id
            or (payload.node_id and payload.node_id != node.id)
            or (node.inventory or {}).get("is_mock") or device.kind != "cuda"):
        raise Problem(422, "DEVICE_NODE_MISMATCH", "所选显卡不属于本空间指定的真实节点")
    if not node.approved or not node.enabled or node.revoked or not device.present:
        raise Problem(409, "PINNED_DEVICE_UNAVAILABLE", "指定显卡当前不可用，请重新选择")
    policy = device_policy(db, device.id)
    if any(not actor or not actor.active or not device_allowed(policy, actor, payload.kind) for actor in actors):
        raise Problem(403, "PINNED_DEVICE_FORBIDDEN", "无权在指定显卡上启动训练，或设备用途不匹配")
    if device.memory_mb < payload.min_memory_mb:
        raise Problem(422, "PINNED_DEVICE_MEMORY", "指定显卡不符合最低显存要求")
    # Persist the node together with the stable device ID, so node movement and retirement
    # follow the existing queued-task guard; never fall back to another card.
    payload.node_id = node.id


def create_job(db, actor, workspace_id, payload, *, finalize=None):
    workspace_access(db, actor, workspace_id, action_for(payload.kind, True))
    model, _, _, _ = inputs(db, workspace_id, payload)
    if payload.kind == "train":
        require_training_type(db, actor, model.task_type)
    requested_device(db, workspace_id, payload, actor, lock=True)
    values = payload.model_dump(mode="json")
    job = Job(id=new_id("job"), workspace_id=workspace_id, created_by=actor.id, **values)
    db.add(job)
    audit(db, actor, "jobs.create", job.id, workspace_id)
    if finalize:
        finalize(job)
    commit(db)
    return job


def source_job(db, workspace_id, version):
    if not version.source_ref.startswith("artifact://"):
        return None
    source = db.get(Job, version.source_ref.removeprefix("artifact://"))
    if not source or source.workspace_id != workspace_id or source.status != "succeeded" or not source.artifact_key or source.output_model_version_id != version.id:
        raise Problem(409, "MODEL_NOT_READY", "模型产物未就绪")
    return source


def job_devices(db, job, owner):
    return configured_devices(db, job.workspace_id, owner, device_kind=job.device_kind, node_id=job.node_id, device_id=job.device_id)


def submit_job(db, settings, actor, job, expected, *, finalize=None):
    if job.status != "draft":
        if job.revision == expected + 1 and job.status == "queued":
            return job
        raise Problem(409, "INVALID_STATE", "只有草稿可以提交")
    payload = JobInput(**{key: getattr(job, key) for key in JobInput.model_fields})
    model, version, data, dataset = inputs(db, job.workspace_id, payload)
    owner = db.get(User, job.created_by)
    if job.kind == "train":
        require_training_type(db, actor, model.task_type)
        if owner is not actor:
            require_training_type(db, owner, model.task_type)
    requested_device(db, job.workspace_id, payload, actor, owner, lock=True)
    if job.node_id and not job.device_id:
        target = find_asset(db, ComputeNode, job.workspace_id, job.node_id)
        lock_node(db, target)
        if (target.workspace_id != job.workspace_id or target.revoked or
                bool((target.inventory or {}).get("is_mock")) != job.mock):
            raise Problem(409, "NODE_UNAVAILABLE", "节点已更改或退役，请重新选择")
        devices = job_devices(db, job, db.get(User, job.created_by))
        if devices and not any(purpose_matches(purpose, job.kind) for _, _, purpose in devices):
            raise Problem(409, "DEVICE_PURPOSE_MISMATCH", "指定节点的设备用途与任务不匹配，请更换节点或自动选择")
    if job.mock:
        candidates = {}
        counts = Counter()
        for node, device, purpose in job_devices(db, job, db.get(User, job.created_by)):
            runtime = (node.inventory or {}).get("runtime", {})
            if (node.enabled and node.inventory.get("is_mock") and purpose_matches(purpose, "train")
                    and model.trainer_id in runtime.get("trainers", ())
                    and device_fits(job, device, runtime)):
                counts[node.id] += 1
                candidates[node.id] = node
        for candidate_id in sorted(candidates):
            if counts[candidate_id] < job.gpu_count:
                continue
            candidate = candidates[candidate_id]
            lock_node(db, candidate)
            if (node_accepts_tasks(candidate, settings) and candidate.workspace_id == job.workspace_id):
                break
        else:
            raise Problem(409, "MOCK_CAPACITY_UNAVAILABLE", "本空间没有在线且匹配卡数、显存和用途的模拟节点")
    source = None if job.mock else source_job(db, job.workspace_id, version)
    if (source and job.kind == "train" and model.trainer_id == SMOLLM2_TRAINER
            and job.config["lora_rank"] != source.config["lora_rank"]):
        raise Problem(422, "ADAPTER_RANK_MISMATCH", "二次微调的 LoRA rank 必须与所选 Adapter 相同")
    uploaded_model = not job.mock and version.source_ref.startswith("upload://") and version.status == "available" and version.storage_key
    if not job.mock and not source and not uploaded_model and version.source_ref != BUILTINS.get(model.trainer_id):
        raise Problem(422, "MODEL_SOURCE_UNSUPPORTED", "当前训练器支持预置基础模型、平台训练产物或受控导入权重，请登记兼容来源")
    if uploaded_model:
        read_verified(settings, version.storage_key, version.sha256, missing_message="导入的模型权重文件缺失")
    if data and not job.mock:
        path = resolve_key(settings, data.storage_key)
        if not path.is_file():
            raise Problem(409, "DATA_NOT_READY", "数据版本文件缺失")
        rows, metadata = parse_samples(path.read_bytes(), dataset.task_type, data.filename, max(settings.max_samples, data.sample_count))
        if metadata["sha256"] != data.sha256:
            raise Problem(409, "DATA_CHANGED", "数据文件校验失败")
        if model.task_type == "image_segmentation":
            if len(rows) < 2:
                raise Problem(422, "INSUFFICIENT_SAMPLES", "分割数据至少需要两组图像和掩码")
            if job.kind == "evaluate" and source:
                from .data_samples import read_source
                train_version = db.get(DatasetVersion, source.dataset_version_id)
                if not train_version:
                    raise Problem(409, "DATA_NOT_READY", "无法核对产物的训练数据版本")
                train_dataset = db.get(Dataset, train_version.dataset_id)
                training, _ = read_source(settings, train_dataset, train_version)
                if {row["image_sha256"] for row in rows} & {row["image_sha256"] for row in training}:
                    raise Problem(422, "EVALUATION_DATA_OVERLAP", "独立评估数据与产物训练数据有重复图片")
        elif model.task_type != "llm_sft":
            labels = Counter(row["label"] for row in rows)
            if not 2 <= len(labels) <= 32 or min(labels.values()) < 2 or any(len(label) > 100 for label in labels):
                raise Problem(422, "INSUFFICIENT_SAMPLES", "分类数据需2～32类、每类至少两条，标签不超过100字")
        elif len(rows) < 2:
            raise Problem(422, "INSUFFICIENT_SAMPLES", "指令数据至少两条")
    lock_platform_settings(db)
    config = platform_config(db)
    queued = db.scalar(select(func.count()).select_from(Job).where(Job.status == "queued", Job.mock.is_(job.mock)))
    if queued >= config.max_queued_jobs:
        raise Problem(429, "QUEUE_LIMIT", "平台排队任务已达上限，请稍后重试")
    db.execute(update(User).where(User.id == actor.id).values(revision=User.revision)
        .execution_options(synchronize_session=False))
    submitter = db.get(User, actor.id)
    db.refresh(submitter)
    now = utcnow()
    cutoff = now - timedelta(seconds=60)
    db.execute(delete(JobSubmission).where(
        JobSubmission.user_id == actor.id, JobSubmission.submitted_at < cutoff))
    recent = db.scalar(select(func.count()).select_from(JobSubmission).where(
        JobSubmission.user_id == actor.id, JobSubmission.submitted_at >= cutoff))
    if recent >= config.user_submit_limit_per_minute:
        raise Problem(429, "SUBMIT_RATE_LIMITED", "提交过于频繁，请稍后重试")
    snapshot = {"protocol_version": 1, "trainer_id": model.trainer_id, "task_type": model.task_type,
                "source_ref": version.source_ref, "model_version_id": version.id, "dataset_version_id": data.id if data else None,
                "dataset_sha256": data.sha256 if data else None, "dataset_format": data.format if data else None,
                "model_sha256": source.artifact_sha256 if source else (version.sha256 if uploaded_model else None), "config": job.config,
                "qwen_revision": QWEN_REVISION if model.trainer_id == "qwen-lora-v1" else None}
    if model.trainer_id == SMOLLM2_TRAINER:
        snapshot["smollm2_revision"] = SMOLLM2_REVISION
    snapshot["sha256"] = hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()
    revision_update(db, job, {"snapshot": snapshot, "status": "queued"}, expected)
    db.add(JobSubmission(id=new_id("jsub"), user_id=actor.id, job_id=job.id, submitted_at=now))
    audit(db, actor, "jobs.submit", job.id, job.workspace_id)
    if finalize:
        finalize(job)
    commit(db)
    return job


def stop_job(db, actor, job, *, expected=None, finalize=None):
    # CAS 防止取消和 Worker 派发互相覆盖。
    desired = "cancelled" if job.status in {"draft", "queued"} else "stopping"
    if job.status in TERMINAL or job.status == "stopping":
        return job
    predicate = [Job.id == job.id, Job.status == job.status]
    if expected is not None:
        predicate.append(Job.revision == expected)
    result = db.execute(update(Job).where(*predicate).values(status=desired, revision=Job.revision + 1)
                        .execution_options(synchronize_session=False))
    if not result.rowcount:
        db.rollback(); raise Problem(409, "STATE_CHANGED", "任务状态已变化，请刷新重试")
    db.refresh(job)
    audit(db, actor, "jobs.stop", job.id, job.workspace_id)
    if finalize:
        finalize(job)
    commit(db)
    return job


def update_job_priority(db, actor, workspace_id, job_id, priority, expected):
    job = find_asset(db, Job, workspace_id, job_id)
    workspace_access(db, actor, workspace_id, "resources.manage")
    if job.status != "queued":
        raise Problem(409, "INVALID_STATE", "只有排队中的任务可以调整优先级")
    old = job.priority
    revision_update(db, job, {"priority": priority}, expected)
    audit(db, actor, f"jobs.priority.{old}.{priority}", job.id, workspace_id)
    commit(db)
    return job


def personal_capacity_available(db, owner, device_kind, workspace_id=None):
    quota = workspace_effective_quota(db, owner, workspace_id) if workspace_id else effective_policy(db, owner)[1]
    own = select(func.count()).select_from(Job).where(Job.status.in_(ACTIVE), Job.created_by == owner.id, Job.mock.is_(False))
    return (db.scalar(own) < quota["concurrent_jobs"]
            and (device_kind != "cuda" or db.scalar(own.where(Job.device_kind == "cuda")) < quota["gpu_count"]))


def queue_reason(db, job, settings):
    if job.status != "queued":
        return None, None
    if job.project_id:
        project = db.get(Project, job.project_id)
        if project and project.archived:
            return "project_archived", "项目已归档，请先恢复项目"
    if job.node_id:
        node = db.get(ComputeNode, job.node_id)
        if node and node.inventory.get("runtime", {}).get("execution_contract_version", 0) < 1:
            return "worker_upgrade_required", "指定节点的 Worker 需要升级"
    if settings is None:
        return "waiting", "等待可用资源或执行额度"
    owner = db.get(User, job.created_by)
    if not owner or not owner.active:
        return "waiting", "等待可用资源或执行额度"
    try:
        workspace_access(db, owner, job.workspace_id, action_for(job.kind, True))
        if job.kind == "train":
            require_training_type(db, owner, (job.snapshot or {}).get("task_type"))
    except Problem as error:
        if error.code == "TRAINING_TYPE_FORBIDDEN":
            return "training_type_forbidden", "等待恢复此训练类型的授权，或取消排队"
        return "waiting", "等待可用资源或执行额度"
    configured = [(node, device, purpose) for node, device, purpose in job_devices(db, job, owner)
                  if bool((node.inventory or {}).get("is_mock")) == job.mock]
    matching = [(node, device) for node, device, purpose in configured if purpose_matches(purpose, job.kind)]
    if job.device_id and not matching:
        return "pinned_device_unavailable", "等待指定显卡恢复或授权；不会自动换卡"
    if configured and not matching:
        return "no_matching_purpose", "等待用途匹配的设备"
    now = utcnow()
    reason = "等待可见且规格匹配的设备"
    progress = 0
    slots_used = {}
    matching_idle = Counter()
    for node, device in matching:
        runtime = node.inventory.get("runtime", {})
        if not device_fits(job, device, runtime):
            continue
        if not node_accepts_tasks(node, settings, now):
            if progress < 1:
                progress, reason = 1, "等待节点上线或恢复接收任务"
            continue
        if runtime.get("execution_contract_version", 0) < 1 or not runtime_fits(job, runtime):
            if progress < 2:
                progress, reason = 2, "等待兼容的 Worker 运行环境"
            continue
        if device.reserved_execution_id is None:
            if node.id not in slots_used:
                slots_used[node.id] = db.scalar(select(func.count()).select_from(Execution).where(
                    Execution.node_id == node.id, Execution.finished_at.is_(None)))
            if slots_used[node.id] < node.slots:
                matching_idle[node.id] += 1
                if matching_idle[node.id] >= job.gpu_count:
                    break
        if progress < 3:
            progress, reason = 3, "等待设备或节点槽位释放"
    else:
        return "no_available_device", reason
    if job.mock:
        return "waiting", "等待模拟调度"
    active = select(func.count()).select_from(Job).where(Job.status.in_(ACTIVE), Job.mock.is_(False))
    if (db.scalar(active) >= platform_config(db).global_concurrent_jobs
            or not personal_capacity_available(db, owner, job.device_kind, job.workspace_id)
            or not allocation_allowed(db, owner, job.device_kind, lock=False)
            or not workspace_allocation_allowed(db, job.workspace_id, job.device_kind)):
        return "quota_full", "等待执行额度"
    return "waiting", "等待可用资源或执行额度"


def job_view(db, job, settings=None):
    from .console import job_summary
    view = job_summary(db, job)
    execution = db.scalar(select(Execution).where(Execution.job_id == job.id))
    view["execution"] = serialize(execution) if execution else None
    view["queue_reason_code"], view["queue_reason"] = queue_reason(db, job, settings)
    return view
