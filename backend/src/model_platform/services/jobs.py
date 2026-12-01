import hashlib
import json
import math

from sqlalchemy import func, select, update

from ..compute_models import ComputeDevice, ComputeNode
from ..database import new_id, utcnow
from ..errors import Problem
from ..job_models import Execution, ExecutionEvent, Job, Project
from ..job_schemas import JobInput
from ..models import Dataset, DatasetVersion, ModelAsset, ModelVersion, User
from ..permissions import effective_policy, workspace_access, workspace_effective_quota
from .common import audit, commit, find_asset, revision_update, serialize
from .dataset_files import parse_samples
from .file_storage import read_verified, resolve_key
from .asset_lifecycle import ensure_active, lock_active
from .budgets import allocation_allowed
from .platform_settings import platform_config
from .resource_policies import configured_devices, device_fits, node_accepts_tasks, node_is_mock, purpose_matches, runtime_fits

ACTIVE = {"preparing", "running", "ready", "stopping"}
TERMINAL = {"succeeded", "failed", "stopped", "cancelled"}
QWEN_REVISION = "c1899de289a04d12100db370d81485cdf75e47ca"
BUILTINS = {"text-classifier-v1": "builtin://text-linear-v1", "image-classifier-v1": "builtin://tiny-cnn-v1", "qwen-lora-v1": "Qwen/Qwen3-0.6B"}


def action_for(kind, write=False):
    return ("services" if kind == "service" else "training") + (".write" if write else ".read")


def get_job(db, actor, workspace_id, job_id, write=False):
    job = find_asset(db, Job, workspace_id, job_id)
    workspace_access(db, actor, workspace_id, action_for(job.kind, write))
    return job


def inputs(db, workspace_id, payload):
    version = db.get(ModelVersion, payload.model_version_id)
    model = db.get(ModelAsset, version.model_id) if version else None
    if not model or model.workspace_id != workspace_id:
        raise Problem(422, "INVALID_MODEL", "请选择本空间模型版本")
    ensure_active(model)
    if payload.config.inference is not None and (payload.kind != "service" or model.trainer_id != "qwen-lora-v1"):
        raise Problem(422, "INVALID_INFERENCE", "推理输出配置仅用于Qwen在线服务")
    if payload.project_id:
        lock_active(db, find_asset(db, Project, workspace_id, payload.project_id))
    if payload.node_id:
        find_asset(db, ComputeNode, workspace_id, payload.node_id)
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


def create_job(db, actor, workspace_id, payload):
    workspace_access(db, actor, workspace_id, action_for(payload.kind, True))
    inputs(db, workspace_id, payload)
    values = payload.model_dump(mode="json")
    job = Job(id=new_id("job"), workspace_id=workspace_id, created_by=actor.id, **values)
    db.add(job); audit(db, actor, "jobs.create", job.id, workspace_id); commit(db)
    return job


def clone_job(db, actor, workspace_id, job_id, idempotency_key=None):
    """一键克隆作业（57-3）：任意状态、任意类型都可按原参数复制为新草稿。
    与重跑的区别：重跑只接受已结束作业、改名“ · 重跑”；克隆不限制状态、
    改名“ · 副本”，新草稿不带旧的执行记录、快照与结果，提交前可在向导里
    改参数；模型/数据集已归档或失效时沿用 create_job 同一校验口径，直接 422。"""
    job = get_job(db, actor, workspace_id, job_id, True)
    if idempotency_key:
        drafts = db.scalars(select(Job).where(Job.workspace_id == workspace_id, Job.created_by == actor.id,
                                              Job.status == "draft").order_by(Job.created_at.desc()).limit(50)).all()
        for existing in drafts:
            if (existing.snapshot or {}).get("clone_idempotency_key") == idempotency_key:
                return existing
    payload = JobInput(**{key: getattr(job, key) for key in JobInput.model_fields})
    payload.name = job.name[:95] + " · 副本"
    created = create_job(db, actor, workspace_id, payload)
    if idempotency_key:
        created.snapshot = {**(created.snapshot or {}), "clone_idempotency_key": idempotency_key}
        commit(db)
    return created


def source_job(db, workspace_id, version):
    if not version.source_ref.startswith("artifact://"):
        return None
    source = db.get(Job, version.source_ref.removeprefix("artifact://"))
    if not source or source.workspace_id != workspace_id or source.status != "succeeded" or not source.artifact_key or source.output_model_version_id != version.id:
        raise Problem(409, "MODEL_NOT_READY", "模型产物未就绪")
    return source


def job_devices(db, job, owner):
    return configured_devices(db, job.workspace_id, owner, device_kind=job.device_kind, node_id=job.node_id)


def submit_job(db, settings, actor, job, expected):
    if job.status != "draft":
        if job.revision == expected + 1 and job.status == "queued":
            return job
        raise Problem(409, "INVALID_STATE", "只有草稿可以提交")
    payload = JobInput(**{key: getattr(job, key) for key in JobInput.model_fields})
    model, version, data, dataset = inputs(db, job.workspace_id, payload)
    if job.node_id:
        devices = job_devices(db, job, db.get(User, job.created_by))
        if devices and not any(purpose_matches(purpose, job.kind) for _, _, purpose in devices):
            raise Problem(409, "DEVICE_PURPOSE_MISMATCH", "指定节点的设备用途与任务不匹配，请更换节点或自动选择")
    source = source_job(db, job.workspace_id, version)
    uploaded_model = version.source_ref.startswith("upload://") and version.status == "available" and version.storage_key
    if not source and not uploaded_model and version.source_ref != BUILTINS.get(model.trainer_id):
        raise Problem(422, "MODEL_SOURCE_UNSUPPORTED", "当前训练器支持预置基础模型、平台训练产物或受控导入权重，请登记兼容来源")
    if uploaded_model:
        read_verified(settings, version.storage_key, version.sha256, missing_message="导入的模型权重文件缺失")
    if data:
        path = resolve_key(settings, data.storage_key)
        if not path.is_file():
            raise Problem(409, "DATA_NOT_READY", "数据版本文件缺失")
        rows, metadata = parse_samples(path.read_bytes(), dataset.task_type, data.filename, settings.max_samples)
        if metadata["sha256"] != data.sha256:
            raise Problem(409, "DATA_CHANGED", "数据文件校验失败")
        if model.task_type != "llm_sft":
            from collections import Counter
            labels = Counter(row["label"] for row in rows)
            if not 2 <= len(labels) <= 32 or min(labels.values()) < 2 or any(len(label) > 100 for label in labels):
                raise Problem(422, "INSUFFICIENT_SAMPLES", "分类数据需2～32类、每类至少两条，标签不超过100字")
        elif len(rows) < 2:
            raise Problem(422, "INSUFFICIENT_SAMPLES", "指令数据至少两条")
    snapshot = {"protocol_version": 1, "trainer_id": model.trainer_id, "task_type": model.task_type,
                "source_ref": version.source_ref, "model_version_id": version.id, "dataset_version_id": data.id if data else None,
                "dataset_sha256": data.sha256 if data else None, "dataset_format": data.format if data else None,
                "model_sha256": source.artifact_sha256 if source else (version.sha256 if uploaded_model else None), "config": job.config,
                "qwen_revision": QWEN_REVISION if model.trainer_id == "qwen-lora-v1" else None}
    snapshot["sha256"] = hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()
    revision_update(db, job, {"snapshot": snapshot, "status": "queued"}, expected)
    audit(db, actor, "jobs.submit", job.id, job.workspace_id); commit(db)
    return job


def stop_job(db, actor, job):
    # CAS 防止取消和 Worker 派发互相覆盖。
    desired = "cancelled" if job.status in {"draft", "queued"} else "stopping"
    if job.status in TERMINAL or job.status == "stopping":
        return job
    result = db.execute(update(Job).where(Job.id == job.id, Job.status == job.status).values(status=desired, revision=Job.revision + 1).execution_options(synchronize_session=False))
    if not result.rowcount:
        db.rollback(); raise Problem(409, "STATE_CHANGED", "任务状态已变化，请刷新重试")
    audit(db, actor, "jobs.stop", job.id, job.workspace_id); commit(db); db.refresh(job)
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
    own = select(func.count()).select_from(Job).where(Job.status.in_(ACTIVE), Job.created_by == owner.id)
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
    except Problem:
        return "waiting", "等待可用资源或执行额度"
    configured = job_devices(db, job, owner)
    matching = [(node, device) for node, device, purpose in configured if purpose_matches(purpose, job.kind)]
    if configured and not matching:
        return "no_matching_purpose", "等待用途匹配的设备"
    now = utcnow()
    reason = "等待可见且规格匹配的设备"
    progress = 0
    slots_used = {}
    for node, device in matching:
        runtime = node.inventory.get("runtime", {})
        # 显式指定到 mock 节点的 cuda 作业：该节点的 mock cuda 设备算匹配，
        # 与 scheduler.claim 的认领口径一致；未指定节点时不放行，排队原因
        # 仍报无可用设备。
        if not device_fits(job, device, runtime,
                           mock_cuda_ok=node_is_mock(node, [device]) and job.node_id == node.id):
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
                break
        if progress < 3:
            progress, reason = 3, "等待设备或节点槽位释放"
    else:
        return "no_available_device", reason
    active = select(func.count()).select_from(Job).where(Job.status.in_(ACTIVE))
    if (db.scalar(active) >= platform_config(db).global_concurrent_jobs
            or not personal_capacity_available(db, owner, job.device_kind)
            or not allocation_allowed(db, owner, job.device_kind, lock=False)):
        return "quota_full", "等待执行额度"
    return "waiting", "等待可用资源或执行额度"


def job_is_mock(db, job, execution=None):
    """作业是否跑在演示（mock）节点上：执行节点的节点名以 mock- 开头，
    或该节点任一设备型号以 mock 开头（与前端 isMockNode 同一口径）。
    失败作业的 result 不带 mock 标记（executor 失败三路只写空 result 或
    failure_stage），详情页徽标判定只能走执行节点；无执行记录或节点
    已删时返回 False。"""
    node_id = (execution.node_id if execution else None) or job.node_id
    if not node_id:
        return False
    node = db.get(ComputeNode, node_id)
    if node is None:
        return False
    if node.name.startswith("mock-"):
        return True
    return db.scalar(select(func.count()).select_from(ComputeDevice).where(
        ComputeDevice.node_id == node.id,
        ComputeDevice.name.startswith("mock", autoescape=True))) > 0


def job_mock_flags(db, jobs, executions=None):
    """批量判定一批作业是否跑在演示节点上：与 job_is_mock 同一口径
    （执行节点名以 mock- 开头，或该节点任一设备型号以 mock 开头），
    一次取齐执行记录、节点与 mock 设备归属，避免列表每行多查；
    无执行记录时回落 job.node_id，节点已删或无节点时为 False。"""
    jobs = list(jobs)
    if not jobs:
        return {}
    if executions is None:
        executions = {}
        for execution in db.scalars(select(Execution).where(Execution.job_id.in_([job.id for job in jobs]))):
            executions.setdefault(execution.job_id, execution)
    node_ids = {}
    for job in jobs:
        execution = executions.get(job.id)
        node_ids[job.id] = (execution.node_id if execution else None) or job.node_id
    ids = {node_id for node_id in node_ids.values() if node_id}
    nodes = {node.id: node for node in db.scalars(select(ComputeNode).where(ComputeNode.id.in_(ids)))} if ids else {}
    mock_device_nodes = {row[0] for row in db.execute(select(ComputeDevice.node_id).where(
        ComputeDevice.node_id.in_(ids), ComputeDevice.name.startswith("mock", autoescape=True)).distinct())} if ids else {}
    flags = {}
    for job in jobs:
        node = nodes.get(node_ids[job.id])
        flags[job.id] = bool(node) and (node.name.startswith("mock-") or node_ids[job.id] in mock_device_nodes)
    return flags


def job_view(db, job, settings=None):
    from .console import job_summary
    from .job_failures import failure_detail
    execution = db.scalar(select(Execution).where(Execution.job_id == job.id))
    view = job_summary(db, job, execution=execution)
    view["execution"] = serialize(execution) if execution else None
    view["queue_reason_code"], view["queue_reason"] = queue_reason(db, job, settings)
    if job.status == "failed":
        view["failure"] = failure_detail(db, job)
    return view


# 作业对比（57-1）：两份 result 里可比的数值指标并集；训练配置的已知参数排前、其余按字母序。
COMPARE_METRICS = ("accuracy", "macro_f1", "loss", "validation_loss", "perplexity",
                   "samples", "training_samples", "validation_samples", "response_tokens")
CONFIG_ORDER = ("epochs", "batch_size", "learning_rate", "validation_ratio", "seed", "max_length", "lora_rank")
# 训练曲线已知指标键（60-3 前只返回这四键；现为排序锚点：已知键排前，
# 其余数值键按字母序排后）。epoch/step 不是指标，不进曲线。
CURVE_KEYS = ("loss", "val_loss", "accuracy", "val_accuracy")
CURVE_NON_METRIC_KEYS = ("epoch", "step")


def _job_curve(db, job):
    """一条作业的训练曲线（57-2，60-3 扩展）：取执行记录里 type=metric 的
    事件 payload，epoch 作横轴，其余全部有限数值键作指标（已知四键 + 训练
    器未来上报的新指标；epoch/step 不是指标，不进曲线；非数值/非有限值
    记 null、不补零），按 epoch 升序；各点键集合取全作业并集（缺失记 null），
    形状统一；无执行记录或无指标事件时返回空数组——后端不编造曲线，mock
    作业的确定性曲线由前端按 worker mock_curve 同形状合成（见 training-curves.js）。"""
    execution = db.scalar(select(Execution).where(Execution.job_id == job.id))
    if not execution:
        return []
    rows = db.scalars(select(ExecutionEvent).where(
        ExecutionEvent.execution_id == execution.id,
        ExecutionEvent.type == "metric").order_by(ExecutionEvent.seq)).all()
    raw = []
    keys = set()
    for row in rows:
        payload = row.payload or {}
        epoch = payload.get("epoch")
        if type(epoch) not in (int, float) or not math.isfinite(epoch):
            continue
        point = {}
        for key, value in payload.items():
            if key in CURVE_NON_METRIC_KEYS:
                continue
            if type(value) in (int, float) and math.isfinite(value):
                point[key] = value
                keys.add(key)
        raw.append((epoch, point))
    ordered = [key for key in CURVE_KEYS if key in keys] + sorted(keys - set(CURVE_KEYS))
    points = [{"epoch": epoch, **{key: point.get(key) for key in ordered}} for epoch, point in raw]
    points.sort(key=lambda point: point["epoch"])
    return points


def _compare_number(result, key):
    value = (result or {}).get(key)
    return value if type(value) in (float, int) and math.isfinite(value) else None


def compare_jobs(db, actor, workspace_id, job_ids, settings=None):
    """两条训练作业并排对比：指标、配置差异与结果摘要（57-1）。
    仅支持训练任务（评估对比走 /evaluation-comparison，2～6 条）；
    配置差异取两份 config 的并集键，指标取两份 result 里已知数值指标的
    并集；每条作业仍返回完整 job_view（含执行记录、排队原因与失败摘要），
    供对比页渲染结果摘要；未完成作业的指标缺失时记 null、不补零。"""
    if len(job_ids) != 2 or len(set(job_ids)) != 2:
        raise Problem(422, "INVALID_SELECTION", "请选择两条不同的训练作业")
    jobs = [get_job(db, actor, workspace_id, job_id) for job_id in job_ids]
    if any(job.kind != "train" for job in jobs):
        raise Problem(422, "INVALID_JOB_KIND", "作业对比仅支持训练任务")
    configs = [job.config or {} for job in jobs]
    keys = sorted({*configs[0], *configs[1]},
                  key=lambda key: (CONFIG_ORDER.index(key) if key in CONFIG_ORDER else len(CONFIG_ORDER), key))
    config_diff = [{"key": key, "a": configs[0].get(key), "b": configs[1].get(key),
                    "same": configs[0].get(key) == configs[1].get(key)} for key in keys]
    metric_keys = [key for key in COMPARE_METRICS
                   if key in (jobs[0].result or {}) or key in (jobs[1].result or {})]
    metrics = [{"key": key, "a": _compare_number(jobs[0].result, key),
                "b": _compare_number(jobs[1].result, key)} for key in metric_keys]
    return {"jobs": [job_view(db, job, settings) for job in jobs],
            "config_diff": config_diff, "metrics": metrics,
            "curves": [_job_curve(db, job) for job in jobs]}
