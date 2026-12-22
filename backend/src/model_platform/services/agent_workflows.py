"""Finite experiment plans, durable checkpoints and narrowly typed tool calls."""
from datetime import datetime, timedelta
import logging
import math

from sqlalchemy import func, select, update
from sqlalchemy.exc import SQLAlchemyError

from ..assistant_models import AgentWorkflow as Flow
from ..data_models import DataOperation
from ..data_schemas import OperationInput
from ..database import aware, new_id, utcnow
from ..errors import Problem
from ..job_models import Job
from ..job_schemas import JobInput, TrainConfig
from ..models import ModelAsset, ModelVersion, User
from ..permissions import require_training_type, workspace_access
from ..workflow_schemas import WorkflowInput
from . import agent_authorization, workflow_hf
from .agent_registry import WORKFLOW_OPS, workflow_access
from .asset_lifecycle import ensure_active
from .common import audit, commit
from .data_operations import create_operation, publish_operation
from .data_samples import source
from .hf_datasets import source_url
from .jobs import BUILTINS, TERMINAL, create_job, queue_reason, submit_job
from .platform_settings import dataset_limits


STEPS = {
    "inspect": "检查数据与模型", "import": "导入公开 Hugging Face 文件", "prepare": "创建数据处理",
    "prepared": "等待数据处理", "publish": "发布数据版本",
    "train_draft": "创建训练草稿", "train_submit": "提交真实训练", "train_wait": "等待训练完成",
    "evaluate_draft": "创建评估草稿", "evaluate_submit": "提交独立评估", "evaluate_wait": "等待评估结果",
    "service_draft": "创建内部推理草稿", "service_submit": "启动内部推理服务",
    "service_wait": "等待推理服务就绪", "report": "汇总实验报告",
}
KINDS = {key: key.split("_")[0] for key in STEPS if key.endswith(("_draft", "_submit", "_wait"))}
ACTIVE = ("runnable", "waiting", "approval", "fetching")
REUSABLE = {"inspect": "workflow_inspect", "prepare": "workflow_prepare"}


def _actions(db, actor, workspace_id, *actions):
    if actor is None or not actor.active:
        raise Problem(403, "FORBIDDEN", "实验所属账号已停用")
    workspace_access(db, actor, workspace_id, "assistants.use")
    for action in actions:
        workspace_access(db, actor, workspace_id, action)


def _baseline(db, actor, workspace_id, plan):
    actions = ["datasets.read", "models.read", "training.read", "training.write"]
    if plan.hf or plan.clean or not plan.evaluation_version_id:
        actions.append("datasets.write")
    if plan.service:
        actions += ["services.read", "services.write"]
    _actions(db, actor, workspace_id, *actions)


def _owned(db, actor, workspace_id, flow_id, lock=False):
    _actions(db, actor, workspace_id)
    filters = (Flow.id == flow_id, Flow.workspace_id == workspace_id, Flow.actor_id == actor.id)
    if lock:
        db.execute(update(Flow).where(*filters).values(revision=Flow.revision)
                   .execution_options(synchronize_session=False))
    item = db.scalar(select(Flow).where(*filters).execution_options(populate_existing=True))
    if item is None:
        raise Problem(404, "NOT_FOUND", "工作流不存在")
    return item


def _safe_error(error):
    if isinstance(error, Problem):
        return {"code": error.code, "message": error.message[:250]}
    return {"code": "WORKFLOW_ERROR", "message": "步骤未完成，请检查配置后重试"}


def _view(db, actor, item, details=True):
    value = {"id": item.id, "name": item.plan["name"], "status": item.state,
             "step": item.step, "label": STEPS[item.step], "revision": item.revision,
             "created_at": aware(item.created_at).isoformat(), "retries": item.retries}
    if not details:
        return value
    # The row is private. Do not return asset identifiers, report, or plan details after access is lost.
    try:
        _actions(db, actor, item.workspace_id, "datasets.read", "models.read", "training.read")
        if item.plan["service"]:
            _actions(db, actor, item.workspace_id, "services.read")
    except Problem:
        return {**value, "restricted": True}
    approval = item.approval
    return {**value, "context": item.context, "trace": item.trace, "error": item.error,
            "approval": approval if item.state == "approval" else {},
            "plan": {k: v for k, v in item.plan.items() if k not in {"key", "hf"}},
            "source": "Hugging Face" if item.plan["hf"] else "当前空间"}


def view(db, actor, workspace_id, flow_id):
    return _view(db, actor, _owned(db, actor, workspace_id, flow_id))


def list_flows(db, actor, workspace_id):
    _actions(db, actor, workspace_id)
    rows = db.scalars(select(Flow).where(Flow.workspace_id == workspace_id, Flow.actor_id == actor.id)
                      .order_by(Flow.created_at.desc(), Flow.id).limit(30))
    return [_view(db, actor, row, details=False) for row in rows]


def create(db, actor, workspace_id, plan, *, finalize=None):
    _baseline(db, actor, workspace_id, plan)
    if plan.hf:
        source_url(plan.hf.repo_id, plan.hf.file_path, plan.hf.revision)
    # Serialize the per-owner pending-workflow cap and submit-key check.
    db.execute(update(User).where(User.id == actor.id).values(revision=User.revision)
               .execution_options(synchronize_session=False))
    existing = db.scalar(select(Flow).where(Flow.workspace_id == workspace_id,
                                           Flow.actor_id == actor.id, Flow.request_key == plan.key))
    values = plan.model_dump(mode="json")
    if existing:
        if existing.plan != values:
            raise Problem(409, "WORKFLOW_KEY_REUSED", "提交标识已用于不同计划")
        if finalize:
            finalize(existing)
            commit(db)
        return _view(db, actor, existing)
    recent = db.scalar(select(func.count()).select_from(Flow).where(
        Flow.workspace_id == workspace_id, Flow.actor_id == actor.id, Flow.state.in_(ACTIVE)))
    if recent >= 10:
        raise Problem(429, "WORKFLOW_LIMIT", "你在本空间最多同时保留 10 个进行中的实验")
    item = Flow(id=new_id("awf"), workspace_id=workspace_id, actor_id=actor.id,
                request_key=plan.key, plan=values, state="runnable", step="inspect", next_at=utcnow(),
                context={}, trace=[], approval={}, error={})
    db.add(item)
    audit(db, actor, "agent.workflow.create", item.id, item.workspace_id)
    if finalize:
        finalize(item)
    commit(db)
    return _view(db, actor, item)


def _event(item, status, target="", **details):
    item.trace = [*item.trace[-99:], {
        "step": item.step, "label": STEPS[item.step], "status": status,
        "at": utcnow().isoformat(), "target": target, **details,
    }]
    item.revision += 1


def _checkpoint(item, step, *, context=None, state="runnable", target="", **event_details):
    _event(item, "complete", target, **event_details)
    item.step, item.state, item.approval, item.error, item.next_at = step, state, {}, {}, utcnow()
    if context is not None:
        item.context = context


def _failure(item, error):
    if not isinstance(error, Problem):
        logging.warning("agent_workflow_step_failed id=%s step=%s type=%s", item.id, item.step, type(error).__name__)
    item.state, item.approval, item.error = "failed", {}, _safe_error(error)
    _event(item, "failed", code=item.error["code"])


def _expect(item, expected):
    if item.revision != expected:
        raise Problem(409, "WORKFLOW_CHANGED", "工作流已更新，请刷新后操作")


def cancel(db, actor, workspace_id, flow_id, expected):
    item = _owned(db, actor, workspace_id, flow_id, lock=True)
    _expect(item, expected)
    if item.state in ("succeeded", "cancelled"):
        return _view(db, actor, item)
    item.state, item.approval, item.error = "cancelled", {}, {}
    _event(item, "cancelled")
    audit(db, actor, "agent.workflow.cancel", item.id, item.workspace_id)
    commit(db)
    return _view(db, actor, item)


def retry(db, actor, workspace_id, flow_id, expected):
    item = _owned(db, actor, workspace_id, flow_id, lock=True)
    _expect(item, expected)
    plan = WorkflowInput.model_validate(item.plan)
    _baseline(db, actor, workspace_id, plan)
    if item.state != "failed" or item.retries >= 3:
        raise Problem(409, "WORKFLOW_RETRY_UNAVAILABLE", "仅失败或过期的工作流可重试，最多 3 次")
    memory = dict(item.context)
    if item.step in {"prepare", "prepared", "publish"} and memory.get("operation_id"):
        operation = db.get(DataOperation, memory["operation_id"])
        if operation and operation.status in {"queued", "running"}:
            item.step = "prepared"
        elif not operation or operation.status in {"failed", "cancelled"}:
            memory.pop("operation_id", None)
            item.step = "prepare"
        elif operation.status == "published":
            raise Problem(409, "WORKFLOW_RETRY_UNAVAILABLE", "该数据操作已在其他入口发布，请用结果创建新实验")
    kind = KINDS.get(item.step)
    if kind:
        job = db.get(Job, memory.get(kind + "_job_id")) if memory.get(kind + "_job_id") else None
        if (not job or job.status in TERMINAL - {"succeeded"}
                or (job.status == "draft" and item.error.get("code") == "WORKFLOW_DRAFT_EDITED")):
            memory.pop(kind + "_job_id", None)
            item.step = kind + "_draft"
        elif item.step.endswith("_submit") and job.status != "draft":
            raise Problem(409, "WORKFLOW_RETRY_UNAVAILABLE", "该草稿已从其他入口提交，请到任务页面处理")
    item.context = memory
    item.state, item.approval, item.error, item.next_at = "runnable", {}, {}, utcnow()
    item.retries += 1
    _event(item, "retry")
    audit(db, actor, "agent.workflow.retry", item.id, item.workspace_id)
    commit(db)
    return _view(db, actor, item)


def _approval(db, actor, item, summary, target="", revision=None):
    """One-use approvals stay on the exact workflow checkpoint, never a wildcard."""
    tool = REUSABLE.get(item.step)
    if tool:
        workflow_access(db, actor, item.workspace_id, tool)
    value = item.approval
    if value.get("decision") == "once":
        if value.get("step") != item.step or value.get("target") != target or value.get("revision") != revision or value["summary"] != summary:
            raise Problem(409, "WORKFLOW_APPROVAL_CHANGED", "操作内容已变化，请重新确认")
        if aware(datetime.fromisoformat(value["expires_at"])) <= utcnow():
            raise Problem(409, "WORKFLOW_APPROVAL_EXPIRED", "本次批准已过期，请重新预览")
        return True
    # Always/checkpoint approvals do not authorize a mismatched action.
    if tool and agent_authorization.consume_workflow_grant(db, actor, item.workspace_id, tool):
        return True
    expires = utcnow() + timedelta(minutes=10)
    item.approval = {
        "step": item.step, "tool": tool, "nonce": new_id("apv"), "label": STEPS[item.step],
        "summary": summary, "expires_at": expires.isoformat(), "target": target, "revision": revision,
        "can_always": bool(tool),
    }
    item.state, item.next_at = "approval", expires
    _event(item, "approval", target)
    commit(db)
    return False


def decide(db, actor, workspace_id, flow_id, decision):
    item = _owned(db, actor, workspace_id, flow_id, lock=True)
    value = item.approval
    if item.state != "approval" or value.get("nonce") != decision.nonce:
        raise Problem(409, "WORKFLOW_APPROVAL_CHANGED", "操作已变化，请重新查看批准项")
    if aware(datetime.fromisoformat(value["expires_at"])) <= utcnow():
        raise Problem(409, "WORKFLOW_APPROVAL_EXPIRED", "操作已过期，请重新预览")
    if decision.mode == "deny":
        item.state, item.approval = "cancelled", {}
        _event(item, "denied", value["target"])
    else:
        _baseline(db, actor, workspace_id, WorkflowInput.model_validate(item.plan))
        tool = value.get("tool")
        if decision.mode == "always" and not tool:
            raise Problem(422, "WORKFLOW_ONCE_ONLY", "此操作只能批准本次确切参数")
        # Safe tools use the same revocable store as manual settings.
        if decision.mode == "always":
            agent_authorization.save_workflow_grant(db, actor, workspace_id, tool, "always")
        elif tool:
            workflow_access(db, actor, workspace_id, tool)
        item.approval = {**value, "decision": decision.mode}
        item.state, item.next_at = "runnable", utcnow()
        _event(item, "approved", value["target"], mode=decision.mode)
    audit(db, actor, "agent.workflow." + decision.mode, item.id, item.workspace_id)
    commit(db)
    return _view(db, actor, item)


def _data(db, item, version_id, task_type, training=False):
    dataset, version = source(db, item.workspace_id, version_id)
    ensure_active(dataset)
    if dataset.task_type != task_type or version.status != "available":
        raise Problem(422, "INVALID_DATASET", "数据版本未就绪或类型与模型不匹配")
    if training and version.provenance.get("partition") in {"test", "validation"}:
        raise Problem(422, "EVALUATION_PARTITION", "测试或验证数据不能用于训练")
    return dataset, version


def _model(db, item, plan):
    version = db.get(ModelVersion, plan.model_version_id)
    model = db.get(ModelAsset, version.model_id) if version else None
    if not model or model.workspace_id != item.workspace_id:
        raise Problem(404, "NOT_FOUND", "本空间没有这个模型版本")
    ensure_active(model)
    if model.trainer_id not in BUILTINS:
        raise Problem(422, "WORKFLOW_MODEL_UNSUPPORTED", "当前模型没有支持的真实训练器")
    if model.trainer_id == "qwen-lora-v1" and plan.device_kind != "cuda":
        raise Problem(422, "GPU_REQUIRED", "Qwen LoRA 需要 CUDA")
    return model, version


def _inspection(db, actor, item, plan):
    _actions(db, actor, item.workspace_id, "datasets.read", "models.read", "training.read")
    if not _approval(db, actor, item, {
        "模型版本": plan.model_version_id, "训练数据版本": plan.dataset_version_id or "将导入公开 HF 文件",
        "评估方式": plan.evaluation_version_id or "分层划分并使用独立测试分区",
    }):
        return
    model, version = _model(db, item, plan)
    require_training_type(db, actor, model.task_type)
    if plan.hf and plan.hf.task_type != model.task_type:
        raise Problem(422, "INVALID_DATASET", "Hugging Face 数据类型须与模型匹配")
    memory = {**item.context, "task_type": model.task_type,
              "model": f"{model.name} / {version.version}"}
    if plan.evaluation_version_id:
        _, test = _data(db, item, plan.evaluation_version_id, model.task_type)
        if test.provenance.get("partition") in {"train", "validation"}:
            raise Problem(422, "EVALUATION_PARTITION", "请为最终评估选择测试分区或独立的数据版本")
        memory["test_data_id"] = test.id
    if plan.dataset_version_id:
        _, training = _data(db, item, plan.dataset_version_id, model.task_type, training=True)
        memory["source_data_id"] = memory["train_data_id"] = training.id
    _after_source(item, plan, memory, "import" if plan.hf else None)
    audit(db, actor, "agent.workflow.inspect", item.id, item.workspace_id)
    commit(db)


def _after_source(item, plan, memory, forced=None):
    stages = (["clean"] if plan.clean else []) + (["split"] if not plan.evaluation_version_id else [])
    if stages:
        memory["prepare_queue"] = stages
    _checkpoint(item, forced or ("prepare" if stages else "train_draft"),
                context=memory, target=memory.get("train_data_id", ""))


def _import(db, settings, actor, item, plan):
    _actions(db, actor, item.workspace_id, "datasets.read", "datasets.write")
    if not plan.hf:
        raise Problem(409, "INVALID_STATE", "计划没有 Hugging Face 来源")
    limits = dataset_limits(db, settings)
    url = source_url(plan.hf.repo_id, plan.hf.file_path, plan.hf.revision)
    if not _approval(db, actor, item, {
        "公开来源": url, "固定提交": plan.hf.revision, "导入目标": plan.hf.name,
        "数据类型": plan.hf.task_type, "最大字节": limits.max_upload_bytes,
        "请求内容": "只发送公开仓库路径，不发送密钥或工作空间内容",
    }):
        return
    item.state, item.approval = "fetching", {}
    _event(item, "fetching")
    audit(db, actor, "agent.workflow.import", item.id, item.workspace_id)
    revision = item.revision
    commit(db)
    return revision, limits, plan.hf


def _receive_hf(sessions, settings, flow_id, revision, limits, payload):
    def checkpoint(db, content, provenance):
        # Re-lock by exact claim. A cancel during download discards bytes instead of creating a dataset.
        db.execute(update(Flow).where(Flow.id == flow_id).values(revision=Flow.revision)
                   .execution_options(synchronize_session=False))
        item = db.get(Flow, flow_id, populate_existing=True)
        if not item or item.state != "fetching" or item.revision != revision:
            return
        actor = db.get(User, item.actor_id)
        _actions(db, actor, item.workspace_id, "datasets.read", "datasets.write")
        current = dataset_limits(db, settings)
        plan = WorkflowInput.model_validate(item.plan)
        workflow_hf.import_public(db, current, actor, item.workspace_id, payload, content, provenance,
            finalize=lambda versions: _after_source(item, plan, {**item.context, "source_data_id": versions[0].id, "train_data_id": versions[0].id}))
    try:
        content, provenance = workflow_hf.fetch_public(limits, payload, limits.max_upload_bytes)
        with sessions() as db:
            checkpoint(db, content, provenance)
    except Exception as error:
        _mark_failed(sessions, flow_id, revision, error, states=("fetching",))


def _prepare(db, actor, item, plan):
    _actions(db, actor, item.workspace_id, "datasets.read", "datasets.write")
    memory = dict(item.context)
    kind = memory["prepare_queue"][0]
    if not _approval(db, actor, item, {"方法": kind, "数据版本": memory["train_data_id"],
                                      "是否发布": "仅生成候选，发布须单独确认"},
                     target=memory["train_data_id"]):
        return
    _data(db, item, memory["train_data_id"], memory["task_type"], training=True)
    create_operation(db, actor, item.workspace_id,
        OperationInput(name=f"{plan.name} · {'数据清洗' if kind == 'clean' else '分层划分'}",
                       version_id=memory["train_data_id"], kind=kind,
                       options={"seed": plan.config.seed, "train_ratio": 0.7, "validation_ratio": 0.1}),
        finalize=lambda operation: _checkpoint(item, "prepared",
            context={**memory, "operation_id": operation.id}, state="waiting", target=operation.id))


def _operation(db, item):
    operation = db.get(DataOperation, item.context["operation_id"])
    if not operation or (operation.workspace_id, operation.created_by) != (item.workspace_id, item.actor_id):
        raise Problem(404, "NOT_FOUND", "数据处理任务已经不存在")
    return operation


def _wait(db, item, resource_id, state, reason=None):
    if item.context.get("wait_status") != state or item.context.get("wait_reason") != reason:
        item.context = {**item.context, "wait_status": state, "wait_reason": reason}
        _event(item, "waiting", resource_id, observed=state, reason=reason)
    item.state, item.next_at = "waiting", utcnow() + timedelta(seconds=2)
    commit(db)


def _prepared(db, actor, item):
    _actions(db, actor, item.workspace_id, "datasets.read", "datasets.write")
    operation = _operation(db, item)
    if operation.status == "review":
        _checkpoint(item, "publish", target=operation.id)
        commit(db)
    elif operation.status in {"failed", "cancelled", "published"}:
        raise Problem(409, "WORKFLOW_DATA_FAILED", "数据处理未生成可发布候选，请查看数据处理记录")
    else:
        _wait(db, item, operation.id, operation.status)


def _publish(db, settings, actor, item):
    _actions(db, actor, item.workspace_id, "datasets.read", "datasets.write")
    operation = _operation(db, item)
    if operation.status != "review":
        raise Problem(409, "WORKFLOW_APPROVAL_CHANGED", "候选已变化，请检查数据处理记录")
    summary = {"数据处理": operation.name, "源版本": operation.version_id, "方式": operation.kind,
               "候选": [{"分区": c["partition"], "数量": c["sample_count"]} for c in operation.candidates]}
    if not _approval(db, actor, item, summary, operation.id, operation.revision):
        return
    memory = dict(item.context)

    def checkpoint(versions):
        train = next((v for v in versions if v.provenance.get("partition") == "train"), None)
        test = next((v for v in versions if v.provenance.get("partition") == "test"), None)
        if operation.kind == "split" and (not train or not test):
            raise Problem(409, "WORKFLOW_SPLIT_INCOMPLETE", "没有生成独立训练和测试版本")
        memory["train_data_id"] = (train or versions[0]).id
        if test:
            memory["test_data_id"] = test.id
        memory.pop("operation_id", None)
        memory["prepare_queue"] = memory["prepare_queue"][1:]
        _checkpoint(item, "prepare" if memory["prepare_queue"] else "train_draft",
                    context=memory, target=operation.id, outputs=[v.id for v in versions])
        audit(db, actor, "agent.workflow.publish", item.id, item.workspace_id)

    publish_operation(db, settings, actor, operation, finalize=checkpoint)


def _job_acl(db, actor, item, kind):
    action = "services" if kind == "service" else "training"
    _actions(db, actor, item.workspace_id, "models.read", action + ".read", action + ".write")
    if kind != "service":
        _actions(db, actor, item.workspace_id, "datasets.read")


def _job_for(db, item, kind):
    job_id = item.context.get(kind + "_job_id")
    job = db.get(Job, job_id) if job_id else None
    if not job or (job.workspace_id, job.created_by, job.kind) != (item.workspace_id, item.actor_id, kind):
        raise Problem(404, "NOT_FOUND", "实验对应的本人任务不存在")
    return job


def _job_config(plan, task_type, kind):
    if kind != "evaluate":
        return plan.config
    # The worker initializes evaluation with this seed. Qwen additionally uses
    # max_length to truncate both the prompt and target before computing loss.
    # Do not leak optimizer-only settings into the evaluation comparison key.
    runtime = {"seed": plan.config.seed}
    if task_type == "llm_sft":
        runtime["max_length"] = plan.config.max_length
    return TrainConfig(**runtime)


def _draft_job(db, actor, item, plan, kind):
    _job_acl(db, actor, item, kind)
    memory = dict(item.context)
    labels = {"train": "训练", "evaluate": "评估", "service": "推理"}
    dataset_id = memory.get("test_data_id") if kind == "evaluate" else memory["train_data_id"] if kind == "train" else None
    if kind == "train":
        _, train = _data(db, item, dataset_id, memory["task_type"], training=True)
        _, test = _data(db, item, memory["test_data_id"], memory["task_type"])
        if train.id == test.id or train.sha256 == test.sha256:
            raise Problem(422, "WORKFLOW_TEST_NOT_INDEPENDENT", "训练与评估版本相同或内容完全一致")
    model_version_id = plan.model_version_id if kind == "train" else memory["model_output_id"]
    payload = JobInput(name=plan.name + " · " + labels[kind], kind=kind,
        model_version_id=model_version_id, dataset_version_id=dataset_id, device_kind=plan.device_kind,
        node_id=plan.node_id, device_id=plan.device_id if kind == "train" else None,
        config=_job_config(plan, memory["task_type"], kind))
    create_job(db, actor, item.workspace_id, payload, finalize=lambda job: _checkpoint(
        item, kind + "_submit", context={**memory, kind + "_job_id": job.id}, target=job.id))


def _submit_job(db, settings, actor, item, plan, kind):
    _job_acl(db, actor, item, kind)
    job = _job_for(db, item, kind)
    if job.status != "draft":
        raise Problem(409, "WORKFLOW_APPROVAL_CHANGED", "任务不再是可确认的草稿")
    # Bind the workflow meaning as well as the draft revision, even if somebody edits it before the preview.
    expected_model = plan.model_version_id if kind == "train" else item.context.get("model_output_id")
    expected_data = item.context.get("train_data_id" if kind == "train" else "test_data_id") if kind != "service" else None
    if job.revision != 1 or job.model_version_id != expected_model or job.dataset_version_id != expected_data or job.mock:
        raise Problem(409, "WORKFLOW_DRAFT_EDITED", "任务草稿已被编辑，请用新计划或在原任务页面处理")
    version = db.get(ModelVersion, job.model_version_id)
    model = db.get(ModelAsset, version.model_id) if version else None
    if model is None:
        raise Problem(404, "NOT_FOUND", "模型版本已不存在")
    summary = {"任务": job.name, "模型": model.name + " / " + version.version, "模型版本 ID": job.model_version_id,
               "数据版本": job.dataset_version_id, "设备": job.device_kind, "节点": job.node_id or "调度自动选择",
               "指定显卡": job.device_id, "卡数": job.gpu_count,
               ("评估参数" if kind == "evaluate" else "训练参数"): job.config}
    if kind == "train" and version.source_ref == BUILTINS.get("qwen-lora-v1"):
        summary["外部模型来源"] = "Worker 如未缓存，将按平台固定版本准备 Qwen 基础模型"
    if not _approval(db, actor, item, summary, job.id, job.revision):
        return

    def checkpoint(queued):
        _checkpoint(item, kind + "_wait", target=queued.id, state="waiting")
        audit(db, actor, "agent.workflow.submit." + kind, queued.id, item.workspace_id)

    submit_job(db, settings, actor, job, job.revision, finalize=checkpoint)


def _wait_job(db, settings, actor, item, plan, kind):
    _job_acl(db, actor, item, kind)
    job = _job_for(db, item, kind)
    if kind == "service" and job.status == "ready":
        _checkpoint(item, "report", target=job.id)
    elif kind != "service" and job.status == "succeeded":
        if kind == "train":
            if not job.output_model_version_id or not job.artifact_key:
                raise Problem(409, "WORKFLOW_ARTIFACT_MISSING", "训练结束但没有生成可评估的模型产物")
            _checkpoint(item, "evaluate_draft", context={**item.context, "model_output_id": job.output_model_version_id}, target=job.id)
        else:
            _checkpoint(item, "service_draft" if plan.service else "report", target=job.id)
    elif job.status in TERMINAL:
        raise Problem(409, "WORKFLOW_JOB_FAILED", "下游任务未成功，请查看任务详情后决定是否重试")
    else:
        _, reason = queue_reason(db, job, settings)
        _wait(db, item, job.id, job.status, reason)
        return
    commit(db)


def _result_metrics(job):
    result = job.result or {}
    metrics = result.get("metrics", result)
    keys = ("accuracy", "precision", "recall", "f1", "macro_f1", "loss", "train_loss", "val_loss",
            "perplexity", "eval_loss", "validation_loss", "samples", "sample_count", "validation_samples", "training_samples")
    return {key: metrics[key] for key in keys if isinstance(metrics, dict)
            and type(metrics.get(key)) in (int, float) and math.isfinite(metrics[key])}


def _report(db, actor, item, plan):
    _actions(db, actor, item.workspace_id, "datasets.read", "models.read", "training.read")
    if plan.service:
        _actions(db, actor, item.workspace_id, "services.read")
    train, evaluation = [_job_for(db, item, kind) for kind in ("train", "evaluate")]
    if train.status != "succeeded" or evaluation.status != "succeeded":
        raise Problem(409, "WORKFLOW_REPORT_INCOMPLETE", "训练和评估尚未成功")
    report = {"train": _result_metrics(train), "evaluate": _result_metrics(evaluation),
              "eval_samples": _data(db, item, evaluation.dataset_version_id, item.context["task_type"])[1].sample_count}
    if plan.service:
        service = _job_for(db, item, "service")
        if service.status != "ready":
            raise Problem(409, "WORKFLOW_SERVICE_NOT_READY", "服务不再就绪，请查看推理任务")
        report["service_status"] = service.status
    _checkpoint(item, "report", context={**item.context, "report": report}, state="succeeded")
    audit(db, actor, "agent.workflow.complete", item.id, item.workspace_id)
    commit(db)


def _step(db, settings, actor, item, plan):
    if item.state == "approval":
        raise Problem(409, "WORKFLOW_APPROVAL_EXPIRED", "批准项过期，请重新生成预览")
    # Assignment of a concrete callable is closed over this typed registry.
    handlers = {
        "inspect": lambda: _inspection(db, actor, item, plan),
        "import": lambda: _import(db, settings, actor, item, plan),
        "prepare": lambda: _prepare(db, actor, item, plan),
        "prepared": lambda: _prepared(db, actor, item),
        "publish": lambda: _publish(db, settings, actor, item),
        "report": lambda: _report(db, actor, item, plan),
    }
    if item.step in handlers:
        return handlers[item.step]()
    kind = KINDS[item.step]
    if item.step.endswith("_draft"):
        return _draft_job(db, actor, item, plan, kind)
    if item.step.endswith("_submit"):
        return _submit_job(db, settings, actor, item, plan, kind)
    return _wait_job(db, settings, actor, item, plan, kind)


def _mark_failed(sessions, flow_id, revision, error, states=ACTIVE):
    with sessions() as db:
        db.execute(update(Flow).where(Flow.id == flow_id).values(revision=Flow.revision)
                   .execution_options(synchronize_session=False))
        item = db.get(Flow, flow_id, populate_existing=True)
        if item and item.revision == revision and item.state in states:
            _failure(item, error)
            commit(db)


def recover_workflows(sessions):
    # Only called under the ops runner's exclusive lock. Never replay a possibly executed download.
    with sessions() as db:
        for item in db.scalars(select(Flow).where(Flow.state == "fetching")):
            _failure(item, Problem(409, "WORKFLOW_INTERRUPTED", "公开数据下载中断，请重试并重新确认"))
        commit(db)


def run_workflow(sessions, settings):
    states = ("runnable", "waiting", "approval")
    with sessions() as db:
        flow_id = db.scalar(select(Flow.id).where(Flow.state.in_(states), Flow.next_at <= utcnow())
                            .order_by(Flow.next_at, Flow.id).limit(1))
    if not flow_id:
        return False
    revision = None
    try:
        with sessions() as db:
            db.execute(update(Flow).where(Flow.id == flow_id).values(revision=Flow.revision)
                       .execution_options(synchronize_session=False))
            item = db.get(Flow, flow_id, populate_existing=True)
            if not item or item.state not in states or aware(item.next_at) > utcnow():
                return False
            revision = item.revision
            actor = db.get(User, item.actor_id)
            plan = WorkflowInput.model_validate(item.plan)
            _baseline(db, actor, item.workspace_id, plan)
            outbound = _step(db, settings, actor, item, plan)
        if outbound:
            claimed, limits, payload = outbound
            _receive_hf(sessions, settings, flow_id, claimed, limits, payload)
    except SQLAlchemyError:
        # Transient DB errors must not write a false checkpoint or replay a claimed outbound tool.
        if revision is not None:
            logging.warning("agent_workflow_db_retry id=%s revision=%s", flow_id, revision)
        raise
    except Exception as error:
        if revision is not None:
            _mark_failed(sessions, flow_id, revision, error)
    return True
