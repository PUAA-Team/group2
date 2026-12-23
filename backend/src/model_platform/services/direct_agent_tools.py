"""Typed experiment actions. No hidden orchestration or workflow side effects."""
import math

from ..data_models import DataOperation
from ..data_schemas import OperationInput
from ..database import utcnow
from ..errors import Problem
from ..job_models import Job
from ..job_schemas import JobInput, TrainConfig
from ..models import Dataset, DatasetVersion, ModelAsset, ModelVersion
from ..permissions import require_training_type, workspace_access
from . import agent_asset_actions, agent_platform_actions
from .asset_lifecycle import ensure_active
from .common import audit, commit
from .data_operations import create_operation, publish_operation
from .data_samples import source
from .jobs import BUILTINS, TERMINAL, create_job, queue_reason, requested_device, source_job, submit_job

DATA_READ = ("datasets.read",)
DATA_WRITE = ("datasets.read", "datasets.write")
JOB_READ = ("datasets.read", "models.read", "training.read")
JOB_WRITE = (*JOB_READ, "training.write")

ACTIONS = {
    "split_data": DATA_WRITE, "clean_data": DATA_WRITE, "augment_data": DATA_WRITE,
    "observe_data": DATA_READ, "publish_data": DATA_WRITE,
    "create_train": JOB_WRITE, "submit_job": JOB_WRITE, "observe_job": JOB_READ, "create_eval": JOB_WRITE,
    **agent_platform_actions.ACTIONS, **agent_asset_actions.ACTIONS,
}
EXPERIMENT_WRITE = {"split_data", "clean_data", "augment_data", "publish_data", "create_train", "submit_job", "create_eval"}
WRITE = EXPERIMENT_WRITE | agent_platform_actions.WRITE | agent_asset_actions.WRITE
TOOLS = {
    "split_data": {"dataset": "未划分的 D", "seed": "0..2147483647 可选，默认42（各标签按 70/10/20 划分）"},
    "clean_data": {"dataset": "D", "deduplicate": "是否去重", "trim": "去首尾空白", "drop_unlabeled": "是否丢弃未标注项"},
    "augment_data": {"dataset": "训练或未分区 D", "methods": "文本 punctuation；图像 flip|brightness|noise|rotate|contrast 的列表", "seed": "可选整数"},
    "observe_data": {"preparation": "P（等待划分、清洗或增强候选）"},
    "publish_data": {"preparation": "P（候选 review 后保存为本空间数据版本 D）"},
    "create_train": {"dataset": "D", "model": "M", "device": "cpu|cuda", "gpu": "可选，查询所得 CUDA G 代号",
                     "name": "可选任务名", "epochs": "可选1..100，默认3", "batch_size": "可选1..64，默认8", "seed": "可选整数",
                     "learning_rate": "可选 (0,1]", "validation_ratio": "可选 0.1..0.5",
                     "max_length": "可选 32..512", "lora_rank": "可选 4|8|16",
                     "min_memory_mb": "可选最小显存 MiB", "preemptible": "可选 true|false"},
    "submit_job": {"job": "草稿 J（提交真实任务，需要单独确认）"},
    "observe_job": {"job": "本人的训练或评估 J/R；短暂读取，返回真实状态、排队原因或已完成指标"},
    "create_eval": {"training": "成功且有产物的训练 J", "dataset": "独立测试 D"},
    **agent_platform_actions.TOOLS, **agent_asset_actions.TOOLS,
}


def enabled(run):
    return run.memory.get("engine") == "direct"


def writes_enabled(run):
    # Legacy Operations runners must see the old allow_experiment bit as false.
    return bool(run.memory.get("allow_direct_experiment" if enabled(run) else "allow_experiment")
                and not run.memory.get("read_only"))


def check(db, actor, run, name, *, historical=False):
    if not actor or not actor.active:
        raise Problem(403, "FORBIDDEN", "智能体所属账号已停用")
    workspace_access(db, actor, run.workspace_id, "assistants.use")
    for action in ACTIONS.get(name, ()):
        workspace_access(db, actor, run.workspace_id, action)
    if name in agent_asset_actions.WRITE and not historical and run.memory.get("read_only"):
        raise Problem(403, "AGENT_RUN_READ_ONLY", "只读会话不允许修改平台")
    if name in agent_platform_actions.ACTIONS:
        agent_platform_actions.check(db, actor, run, name, historical=historical)
    if name in EXPERIMENT_WRITE | {"submit_draft"} and not historical and not writes_enabled(run):
        raise Problem(403, "AGENT_RUN_READ_ONLY", "本轮未授权智能体提出实验操作")


def choices(db, actor, run):
    # Capability discovery is permission-based, never dependent on which tool the
    # model happened to call first. Each invocation still validates its receipts.
    for name in ACTIONS:
        try:
            check(db, actor, run, name)
        except Problem:
            continue
        yield name, {"tool": name, **TOOLS[name]}


def _changed():
    return Problem(409, "AGENT_TARGET_CHANGED", "操作目标或版本已变化，请检查后重新开始，未执行此工具")


def _unobserved():
    return Problem(409, "AGENT_UNOBSERVED_VERSION", "只能调用本次执行已观察到的资源代号")


def _ref(run, ref):
    entry = run.memory["catalog"].get(ref)
    if not entry:
        raise _unobserved()
    return entry


def _set_ref(run, ref, value):
    run.memory = {**run.memory, "catalog": {**run.memory["catalog"], ref: value}}


def _next_ref(run, prefix):
    indexes = [int(key[1:]) for key in run.memory["catalog"] if key.startswith(prefix)]
    return prefix + str(1 + max(indexes, default=0))



def _data(db, run, ref, *, role=None):
    expected = _ref(run, ref)
    dataset, version = source(db, run.workspace_id, expected["id"])
    ensure_active(dataset)
    partition = version.provenance.get("partition")
    partition = partition if partition in {"train", "validation", "test"} else "unassigned"
    if (version.status, version.sha256, dataset.task_type, partition) != (
            "available", expected["sha256"], expected["task_type"], expected["partition"]):
        raise _changed()
    if ((role == "train" and partition not in {"train", "unassigned"}) or
            (role == "test" and partition not in {"test", "unassigned"}) or
            (role == "split" and partition != "unassigned")):
        raise Problem(422, "EVALUATION_PARTITION", "数据分区用途与本工具不兼容")
    return dataset, version


def _model(db, run, ref):
    expected = _ref(run, ref)
    version = db.get(ModelVersion, expected["id"])
    asset = db.get(ModelAsset, version.model_id) if version else None
    if (not asset or asset.workspace_id != run.workspace_id or asset.archived or
            (asset.task_type, asset.trainer_id, version.source_ref, version.sha256, version.status) !=
            (expected["task_type"], expected["trainer"], expected["source"], expected["sha256"], expected["status"])):
        raise _changed()
    return asset, version


def _owned(db, run, ref, cls):
    item = db.get(cls, _ref(run, ref)["id"])
    if not item or (item.workspace_id, item.created_by) != (run.workspace_id, run.actor_id):
        raise Problem(404, "NOT_FOUND", "没有本次执行创建的本人任务")
    return item


def _data_info(asset, version):
    return {"名称": asset.name, "版本": version.number, "版本 ID": version.id, "SHA-256": version.sha256,
            "分区": version.provenance.get("partition", "未划分"), "数量": version.sample_count}


def _model_info(asset, version):
    return {"名称": asset.name, "版本": version.version, "版本 ID": version.id, "状态": version.status,
            "SHA-256": version.sha256, "来源": "平台训练产物" if version.source_ref.startswith("artifact://")
            else "平台导入模型" if version.source_ref.startswith("upload://") else version.source_ref}


def _operation_summary(op):
    return {"数据处理 ID": op.id, "修订": op.revision, "源版本": op.version_id,
            "候选": [{"分区": c["partition"], "数量": c["sample_count"], "SHA-256": c["sha256"]} for c in op.candidates]}


def _job_summary(job, asset, model, dataset, version):
    return {"草稿 ID": job.id, "修订": job.revision, "草稿": job.name, "类型": job.kind,
            "模型": _model_info(asset, model), "数据": _data_info(dataset, version),
            "设备": job.device_kind, "固定显卡 ID": job.device_id, "GPU 数": job.gpu_count if job.device_kind == "cuda" else 0,
            "最低显存 MiB": job.min_memory_mb, "参数": job.config,
            "执行": "真实任务，将进入普通队列；不预占硬件或保证启动"}


def _job_link(job):
    return [{"label": "查看" + ("训练" if job.kind == "train" else "评估"), "path": "/runs/" + job.id}]


def _finish(db, actor, run, name, value, *, links=None, card=None):
    from .adaptive_agent import _observe
    _observe(run, name, value, links=links, card=card)
    audit(db, actor, "agent.adaptive.tool." + name, run.id, run.workspace_id)


def _approve(db, run, choice, summary):
    from .adaptive_agent import _tool_prompt, _valid_once
    if not _valid_once(run, choice, summary):
        _tool_prompt(db, run, choice, summary, False)
        return False
    return True


def _prepare_data(db, actor, run, choice):
    kind = {"split_data": "split", "clean_data": "clean", "augment_data": "augment"}[choice.tool]
    asset, version = _data(db, run, choice.dataset, role={"split": "split", "augment": "train"}.get(kind))
    if kind == "split":
        options = {"seed": choice.seed, "train_ratio": 0.7, "validation_ratio": 0.1}
    elif kind == "clean":
        options = {"deduplicate": choice.deduplicate, "trim": choice.trim, "drop_unlabeled": choice.drop_unlabeled}
    else:
        if len(set(choice.methods)) != len(choice.methods):
            raise Problem(422, "UNSUPPORTED_OPERATION", "不能重复选择同一增强方法")
        options = {"seed": choice.seed, "methods": sorted(choice.methods)}
    for key, entry in run.memory["catalog"].items():
        if not key.startswith("P") or entry["source_ref"] != choice.dataset or entry.get("kind", "split") != kind:
            continue
        previous_options = entry.get("options")
        if previous_options is None and kind == "split":
            previous_options = {"seed": entry.get("seed", 42), "train_ratio": 0.7, "validation_ratio": 0.1}
        if previous_options == options:
            operation = _owned(db, run, key, DataOperation)
            _finish(db, actor, run, choice.tool, {"preparation": key, "status": operation.status, "reused": True})
            return commit(db)
    ref = _next_ref(run, "P")
    label = {"split": "划分", "clean": "清洗", "augment": "增强"}[kind]
    name = "智能体 " + run.id[-6:] + " · 数据" + label + " " + ref
    if not _approve(db, run, choice, {"数据": _data_info(asset, version), "参数": options,
                                     "效果": "只生成本空间的" + label + "候选，不发布"}):
        return

    def checkpoint(operation):
        _set_ref(run, ref, {"id": operation.id, "task_type": asset.task_type, "source_ref": choice.dataset,
                           "kind": kind, "options": options})
        _finish(db, actor, run, choice.tool, {"preparation": ref, "status": "queued"})

    create_operation(db, actor, run.workspace_id,
        OperationInput(name=name, version_id=version.id, kind=kind, options=options), finalize=checkpoint)


def _publish_data(db, settings, actor, run, choice, alias):
    op = _owned(db, run, choice.preparation, DataOperation)
    expected = _ref(run, choice.preparation)
    kind = expected.get("kind", "split")
    _, version = _data(db, run, expected["source_ref"], role={"split": "split", "augment": "train"}.get(kind))
    if op.kind != kind or op.version_id != version.id or op.status != "review":
        raise _changed()
    if kind == "split" and not {"train", "test"}.issubset({c["partition"] for c in op.candidates if c["sample_count"] > 0}):
        raise Problem(422, "AGENT_SPLIT_INCOMPLETE", "没有非空的训练和独立测试候选")
    summary = {**_operation_summary(op), "效果": "将这批候选保存为本空间数据版本；不对外发布"}
    if not _approve(db, run, choice, summary):
        return

    def checkpoint(versions):
        rows = []
        for version in versions:
            raw = version.provenance.get("partition")
            part = raw if raw in {"train", "validation", "test"} else "unassigned"
            ref = alias(run, "D", {"id": version.id, "sha256": version.sha256,
                                     "task_type": expected["task_type"], "partition": part})
            rows.append({"ref": ref, "partition": part, "samples": version.sample_count})
        _finish(db, actor, run, choice.tool, {"items": rows})

    publish_operation(db, settings, actor, op, finalize=checkpoint)


def _draft(db, actor, run, choice):
    train = choice.tool == "create_train"
    ref, kind = _next_ref(run, "J"), "train" if train else "evaluate"
    dataset, data = _data(db, run, choice.dataset, role="train" if train else "test")
    training, device_id, min_memory, user_name = None, None, 0, None
    if train:
        asset, model = _model(db, run, choice.model)
        require_training_type(db, actor, asset.task_type)
        config = TrainConfig(epochs=choice.epochs, batch_size=choice.batch_size, seed=choice.seed,
                             learning_rate=choice.learning_rate, validation_ratio=choice.validation_ratio,
                             max_length=choice.max_length, lora_rank=choice.lora_rank, preemptible=choice.preemptible)
        device, min_memory, user_name = choice.device, choice.min_memory_mb, choice.name
        if choice.gpu:
            workspace_access(db, actor, run.workspace_id, "resources.read")
            entry = _ref(run, choice.gpu)
            if entry.get("device") != "cuda" or device != "cuda":
                raise Problem(422, "DEVICE_REQUIRES_REAL_GPU_TRAINING", "固定训练显卡仅适用于真实 CUDA")
            device_id = entry["id"]
    else:
        training = _owned(db, run, choice.training, Job)
        binding = _ref(run, choice.training)
        if training.kind != "train" or training.status != "succeeded" or not training.output_model_version_id or not training.artifact_key:
            raise Problem(409, "AGENT_ARTIFACT_NOT_READY", "本次训练还没有可评估的模型产物")
        _, original = _data(db, run, binding["dataset"], role="train")
        if training.dataset_version_id != original.id or data.id == original.id or data.sha256 == original.sha256:
            raise Problem(422, "AGENT_TEST_NOT_INDEPENDENT", "训练数据与评估数据必须独立且内容不同")
        model = db.get(ModelVersion, training.output_model_version_id)
        asset = db.get(ModelAsset, model.model_id) if model else None
        if not asset or asset.workspace_id != run.workspace_id or asset.archived or source_job(db, run.workspace_id, model) is not training:
            raise _changed()
        config = TrainConfig(seed=training.config["seed"],
            **({"max_length": training.config["max_length"]} if asset.task_type == "llm_sft" else {}))
        device = training.device_kind
    if asset.task_type != dataset.task_type:
        raise Problem(422, "AGENT_MODEL_DATA_MISMATCH", "模型与数据的任务类型不一致")
    if asset.trainer_id == "qwen-lora-v1" and device != "cuda":
        raise Problem(422, "GPU_REQUIRED", "Qwen LoRA 任务需要 CUDA")
    fingerprint = {"dataset": choice.dataset, "kind": kind, "model": _model_info(asset, model),
                   "training": choice.training if training else None, "config": config.model_dump(mode="json"), "device": device,
                   "device_id": device_id, "min_memory": min_memory or None, "user_name": user_name}
    for key, entry in run.memory["catalog"].items():
        if key.startswith("J") and all(entry.get(field) == value for field, value in fingerprint.items()):
            job = _owned(db, run, key, Job)
            _finish(db, actor, run, choice.tool, {"job": key, "kind": kind, "status": job.status, "reused": True,
                    "configuration": _training_configuration(job), "dataset": choice.dataset,
                    **({"model": choice.model} if train else {}),
                    **({"next_tool": "submit_job", "requires_approval": True} if job.status == "draft" else {})},
                    links=_job_link(job))
            commit(db)
            return
    payload = JobInput(name=user_name or ("智能体 " + run.id[-6:] + (" · 训练 " if train else " · 评估 ") + ref),
        kind=kind, model_version_id=model.id, dataset_version_id=data.id, device_kind=device,
        device_id=device_id, min_memory_mb=min_memory, config=config)
    requested_device(db, run.workspace_id, payload, actor)
    summary = {"类型": kind, "名称": payload.name, "模型": _model_info(asset, model),
               "数据": _data_info(dataset, data), "设备": device, "固定显卡 ID": payload.device_id,
               "节点 ID": payload.node_id, "最低显存 MiB": payload.min_memory_mb, "参数": config.model_dump(mode="json"),
               "效果": "只创建本人草稿，不提交"}
    if device_id:
        from ..compute_models import ComputeDevice, ComputeNode
        summary["固定显卡"] = db.get(ComputeNode, payload.node_id).name + " · " + db.get(ComputeDevice, device_id).name
    if training:
        summary["产物任务"] = training.id
    if not _approve(db, run, choice, summary):
        return

    def checkpoint(job):
        _set_ref(run, ref, {"id": job.id, "name": job.name, "node_id": job.node_id, **fingerprint})
        _finish(db, actor, run, choice.tool, {"job": ref, "kind": kind, "status": "draft", "next_tool": "submit_job", "requires_approval": True,
                   "configuration": _training_configuration(job), "dataset": choice.dataset,
                   **({"model": choice.model} if train else {})}, links=_job_link(job))

    create_job(db, actor, run.workspace_id, payload, finalize=checkpoint)


def _submit(db, settings, actor, run, choice):
    job = _owned(db, run, choice.job, Job)
    binding = _ref(run, choice.job)
    dataset, data = _data(db, run, binding["dataset"], role="train" if job.kind == "train" else "test")
    model = db.get(ModelVersion, job.model_version_id)
    asset = db.get(ModelAsset, model.model_id) if model else None
    if (job.revision != 1 or job.status != "draft" or job.mock or job.dataset_version_id != data.id or
            job.name != binding["name"] or job.kind != binding["kind"] or job.gpu_count != 1 or job.node_id != binding.get("node_id") or
            job.device_id != binding.get("device_id") or job.min_memory_mb != (binding.get("min_memory") or 0) or
            not model or not asset or asset.workspace_id != run.workspace_id or asset.archived or
            _model_info(asset, model) != binding["model"] or job.config != binding["config"] or job.device_kind != binding["device"]):
        raise _changed()
    if job.kind == "evaluate":
        training = _owned(db, run, binding["training"], Job)
        _, original = _data(db, run, _ref(run, binding["training"])["dataset"], role="train")
        if original.id == data.id or original.sha256 == data.sha256 or source_job(db, run.workspace_id, model) is not training:
            raise _changed()
    summary = _job_summary(job, asset, model, dataset, data)
    if job.device_id:
        from ..compute_models import ComputeDevice, ComputeNode
        node, card = db.get(ComputeNode, job.node_id), db.get(ComputeDevice, job.device_id)
        if not node or not card or card.node_id != node.id or node.workspace_id != run.workspace_id:
            raise _changed()
        summary["固定显卡"] = node.name + " · " + card.name
    if job.kind == "train" and model.source_ref == BUILTINS["qwen-lora-v1"]:
        summary["外部模型来源"] = "Worker 如未缓存，将按平台固定版本准备 Qwen 基础模型"
    if not _approve(db, run, choice, summary):
        return

    def checkpoint(queued):
        _set_ref(run, choice.job, {**binding, "submitted": True})
        _finish(db, actor, run, choice.tool,
            {"job": choice.job, "kind": queued.kind, "status": queued.status}, links=_job_link(queued))

    submit_job(db, settings, actor, job, job.revision, finalize=checkpoint)


def _metric_receipt(job):
    result = job.result or {}
    metrics = result.get("metrics", result)
    allowed = ("accuracy", "precision", "recall", "f1", "macro_f1", "loss", "train_loss", "val_loss",
               "perplexity", "eval_loss", "validation_loss", "sample_count", "samples",
               "mean_iou", "foreground_iou", "foreground_dice", "valid_pixels")
    return {k: metrics[k] for k in allowed if isinstance(metrics, dict) and type(metrics.get(k)) in (int, float)
            and abs(metrics[k]) <= 10**12 and math.isfinite(metrics[k])}


def _training_configuration(job):
    # Only typed numeric and boolean training settings; no inference data or identifiers.
    allowed = ("epochs", "batch_size", "learning_rate", "validation_ratio", "seed", "max_length", "lora_rank", "preemptible")
    return {key: value for key, value in (job.config or {}).items()
            if key in allowed and type(value) in (int, float, bool)}


def _observe_target(db, settings, actor, run, choice, *, continuing=False):
    from .adaptive_agent import _observation_wait
    name = choice.tool
    if name == "observe_data":
        item = _owned(db, run, choice.preparation, DataOperation)
        ready = item.status in {"review", "published", "failed", "cancelled"}
    else:
        item = agent_platform_actions._job(db, actor, run, choice.job)
        if item.kind not in {"train", "evaluate"}:
            raise Problem(404, "NOT_FOUND", "请使用推理服务的专用状态工具")
        ready = item.status in TERMINAL | {"draft"}
    code, reason = queue_reason(db, item, settings) if name == "observe_job" else (None, None)
    detail = "当前数据处理尚未结束" if name == "observe_data" else {
        "queued": "任务排队中", "preparing": "Worker 准备中", "running": "任务运行中",
        "stopping": "任务正在停止"}.get(item.status, "任务尚未结束")
    if reason:
        detail += "；" + reason
    outcome = _observation_wait(run, choice, continuing, ready, blocked=bool(code and code != "waiting"), detail=detail)
    if outcome is None:
        return commit(db)
    pending_status = "wait_timeout" if outcome == "deadline" else "pending"
    if name == "observe_data":
        value = {"preparation": choice.preparation, "status": item.status if ready else pending_status}
        if not ready:
            value.update(operation_status=item.status, wait_outcome=outcome)
        if item.status == "review":
            value["candidates"] = [{"partition": c["partition"], "samples": c["sample_count"]} for c in item.candidates]
        _finish(db, actor, run, name, value)
    else:
        value = {"kind": item.kind, "status": item.status if ready else pending_status}
        if item.kind == "train":
            value["configuration"] = _training_configuration(item)
            # Observe_job itself requires model/data read permissions. Bind the actual
            # source versions, not the trained artifact or an unrelated latest version.
            from .adaptive_agent import _alias
            original = db.get(DatasetVersion, item.dataset_version_id) if item.dataset_version_id else None
            dataset = db.get(Dataset, original.dataset_id) if original else None
            if original and original.status == "available" and dataset and not dataset.archived and dataset.workspace_id == run.workspace_id:
                part = (original.provenance or {}).get("partition")
                part = part if part in {"train", "validation", "test"} else "unassigned"
                value["dataset"] = _alias(run, "D", {"id": original.id, "task_type": dataset.task_type,
                                                     "sha256": original.sha256, "partition": part})
            model = db.get(ModelVersion, item.model_version_id)
            asset = db.get(ModelAsset, model.model_id) if model else None
            if model and asset and not asset.archived and asset.workspace_id == run.workspace_id and model.status in {"registered", "available"}:
                value["model"] = _alias(run, "M", {"id": model.id, "task_type": asset.task_type,
                    "trainer": asset.trainer_id, "source": model.source_ref, "sha256": model.sha256, "status": model.status})
        if not ready:
            # The observation deadline is not a job terminal state. Preserve the last authoritative job status.
            value.update(job_status=item.status, wait_outcome=outcome)
            if reason:
                value.update(queue_reason_code=code, queue_reason=reason)
        if item.status == "succeeded":
            value["metrics"] = _metric_receipt(item)
            if item.kind == "train":
                from .adaptive_agent import _alias
                version = db.get(ModelVersion, item.output_model_version_id) if item.output_model_version_id else None
                asset = db.get(ModelAsset, version.model_id) if version else None
                value["artifact_ready"] = bool(item.artifact_key and asset and not asset.archived
                                               and asset.workspace_id == run.workspace_id and version.status == "available")
                if value["artifact_ready"]:
                    value["artifact_model"] = _alias(run, "M", {"id": version.id, "task_type": asset.task_type,
                        "trainer": asset.trainer_id, "source": version.source_ref, "sha256": version.sha256,
                        "status": version.status})
        observed = run.memory["observations"].get(name, {})
        card = None
        if ready:
            from .agent_read_tools import _result
            row = _result(db, choice.job, item)
            card = {"kind": "results", "rows": [{**row, "title": item.name, "path": "/runs/" + item.id}]}
        _finish(db, actor, run, name, {**observed, choice.job: value}, links=_job_link(item), card=card)
    commit(db)


def execute(db, settings, actor, run, choice, alias, *, continuing=False):
    name = choice.tool
    if not enabled(run) or name not in ACTIONS or (continuing and not name.startswith("observe_")):
        raise Problem(403, "AGENT_TOOL_NOT_OFFERED", "此运行不能调用该工具")
    check(db, actor, run, name)
    if not continuing and not run.pending.get("decision"):
        fields = {"dataset", "model", "gpu", "job", "training", "preparation", "call", "batch"}
        missing = {field: value for field, value in choice.model_dump(exclude_none=True).items()
                   if field in fields and value not in run.memory["catalog"]}
        if missing:
            _finish(db, actor, run, name, {"status": "missing_reference", "missing": missing,
                    "hint": "先调用查找、资源查询或草稿工具取得当前会话的有效代号，再继续。"})
            return commit(db)
    if name in agent_asset_actions.ACTIONS:
        return agent_asset_actions.execute(db, settings, actor, run, choice, alias)
    if name in agent_platform_actions.ACTIONS:
        return agent_platform_actions.execute(db, settings, actor, run, choice, continuing=continuing)
    if name in {"split_data", "clean_data", "augment_data"}:
        return _prepare_data(db, actor, run, choice)
    if name == "publish_data":
        return _publish_data(db, settings, actor, run, choice, alias)
    if name in {"create_train", "create_eval"}:
        return _draft(db, actor, run, choice)
    if name == "submit_job":
        return _submit(db, settings, actor, run, choice)
    return _observe_target(db, settings, actor, run, choice, continuing=continuing)
