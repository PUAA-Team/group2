"""Single-target platform mutations. Model chooses the next typed tool, never a URL."""
from datetime import datetime, timedelta
from hashlib import sha256

from sqlalchemy import select

from ..administration_schemas import ProfileInput
from ..database import utcnow
from ..errors import Problem
from ..job_models import Job, ServiceCall
from ..job_schemas import CallInput, JobInput
from ..models import ModelAsset, ModelVersion, Workspace
from ..permissions import require_action, workspace_access
from ..schemas import WorkspaceCreate
from .account_mutations import new_workspace, update_profile, update_workspace_name
from .common import audit, commit
from .jobs import TERMINAL, action_for, create_job, stop_job, submit_job
from .service_calls import create_call

ACTIONS = {
    "create_service": ("models.read", "services.read", "services.write"),
    "deploy_service": ("models.read", "services.read", "services.write"),
    "observe_service": ("services.read",),
    "invoke_service": ("services.read", "services.invoke"),
    "observe_call": ("services.read", "services.invoke"),
    "stop_run": (),
    "update_profile": (),
    "create_workspace": (),
    "rename_workspace": ("members.manage",),
}
WRITE = set(ACTIONS) - {"observe_service", "observe_call"}
TOOLS = {
    "create_service": {"model": "可部署的 checkpoint M", "name": "推理服务名", "device": "cpu|cuda"},
    "deploy_service": {"job": "本人推理服务草稿 J/R；批准后排队"},
    "observe_service": {"job": "本人推理服务 J/R；等就绪或终止"},
    "invoke_service": {"job": "已就绪的本人文字服务 J/R", "text": "确切测试文字，需批准"},
    "observe_call": {"call": "内部推理回执 C；预测值仅本地显示"},
    "stop_run": {"job": "本人训练/评估/服务 J/R；批准后停止"},
    "update_profile": {"display_name": "本人新显示名"},
    "create_workspace": {"name": "新建空间名称；不切换"},
    "rename_workspace": {"name": "当前空间的新名称"},
}


def _binding(run, ref):
    return run.memory["catalog"].get(ref, {})


def _job(db, actor, run, ref, *, service=False, write=False):
    item = _binding(run, ref)
    job = db.scalar(select(Job).where(Job.id == item.get("id"), Job.workspace_id == run.workspace_id,
                                     Job.created_by == actor.id, Job.kind == item.get("kind")))
    if not job or (service and job.kind != "service"):
        raise Problem(404, "NOT_FOUND", "请先查询或创建本空间本人的对应任务")
    workspace_access(db, actor, run.workspace_id, action_for(job.kind, write))
    return job


def check(db, actor, run, name, *, historical=False):
    if name in WRITE and not historical and run.memory.get("read_only"):
        raise Problem(403, "AGENT_RUN_READ_ONLY", "只读会话不允许修改平台")
    if name == "create_workspace" and not historical:
        require_action(db, actor, "workspaces.create")
    if name == "stop_run":
        # The real permission is also checked on the specific target at execution.
        for action in ("training.write", "services.write"):
            try:
                workspace_access(db, actor, run.workspace_id, action)
                break
            except Problem:
                continue
        else:
            raise Problem(403, "FORBIDDEN", "没有停止任务的权限")


def _card(title, path="", detail=""):
    return {"kind": "platform", "rows": [{"ref": "1", "title": title, "path": path, "detail": detail}]}


def _finish(db, actor, run, name, value, *, card=None):
    from .adaptive_agent import _observe
    _observe(run, name, value, card=card)
    audit(db, actor, "agent.adaptive.tool." + name, run.id, run.workspace_id)


def _account(db, actor, run, choice):
    from .direct_agent_tools import _approve
    from .adaptive_agent import _alias
    label = choice.tool
    if label == "update_profile":
        db.refresh(actor)
        value = ProfileInput(display_name=choice.display_name)
        if value.display_name == actor.display_name:
            _finish(db, actor, run, label, {"status": "unchanged"})
            return commit(db)
        expected = actor.revision
        summary = {"原显示名": actor.display_name, "新显示名": value.display_name, "资料修订": expected,
                   "效果": "只修改本人显示名，不修改账号、密码或权限"}
        if _approve(db, run, choice, summary):
            update_profile(db, actor, value, expected, finalize=lambda item: _finish(db, actor, run, label,
                {"status": "updated"}, card=_card(item.display_name, detail="本人显示名已修改")))
    elif label == "rename_workspace":
        space = workspace_access(db, actor, run.workspace_id, "members.manage")
        db.refresh(space)
        value = WorkspaceCreate(name=choice.name)
        if value.name == space.name:
            _finish(db, actor, run, label, {"status": "unchanged"})
            return commit(db)
        expected = space.revision
        summary = {"原空间名": space.name, "新空间名": value.name, "空间修订": expected, "效果": "只重命名当前空间"}
        if _approve(db, run, choice, summary):
            update_workspace_name(db, actor, space.id, value, expected, finalize=lambda item: _finish(db, actor, run,
                label, {"status": "updated"}, card=_card(item.name, detail="当前空间名称已修改")))
    else:
        value = WorkspaceCreate(name=choice.name)
        existing = next(((ref, row) for ref, row in run.memory["catalog"].items()
                         if ref.startswith("W") and row["name"] == value.name), None)
        if existing and db.get(Workspace, existing[1]["id"]):
            _finish(db, actor, run, label, {"status": "created", "workspace": existing[0], "reused": True})
            return commit(db)
        if _approve(db, run, choice, {"名称": value.name, "效果": "创建本人所有的独立空间，不切换当前空间"}):
            def done(item):
                ref = _alias(run, "W", {"id": item.id, "name": item.name})
                _finish(db, actor, run, label, {"status": "created", "workspace": ref},
                        card=_card(item.name, detail="新空间已创建，可在空间列表切换"))
            new_workspace(db, actor, value, finalize=done)


def _create(db, actor, run, choice):
    from .direct_agent_tools import _approve, _model, _model_info, _next_ref, _set_ref
    asset, version = _model(db, run, choice.model)
    payload = JobInput(name=choice.name, kind="service", model_version_id=version.id, device_kind=choice.device)
    from .jobs import inputs
    inputs(db, run.workspace_id, payload)
    fingerprint = {"kind": "service", "model": choice.model, "device": choice.device, "name": choice.name}
    for key, entry in run.memory["catalog"].items():
        if key.startswith("J") and all(entry.get(k) == v for k, v in fingerprint.items()):
            job = _job(db, actor, run, key, service=True)
            _finish(db, actor, run, choice.tool, {"job": key, "status": job.status, "reused": True})
            return commit(db)
    if not _approve(db, run, choice, {"名称": payload.name, "模型": _model_info(asset, version),
                                      "设备": choice.device, "效果": "只创建推理服务草稿，不部署"}):
        return
    ref = _next_ref(run, "J")
    def done(job):
        _set_ref(run, ref, {**fingerprint, "id": job.id})
        _finish(db, actor, run, choice.tool, {"job": ref, "status": "draft"},
                card=_card(job.name, "/runs/" + job.id, "推理草稿已创建，尚未部署"))
    create_job(db, actor, run.workspace_id, payload, finalize=done)


def _deploy(db, settings, actor, run, choice, job):
    from .direct_agent_tools import _approve, _model_info
    if job.status != "draft" or job.mock:
        raise Problem(409, "INVALID_STATE", "只有真实推理草稿可以部署")
    version = db.get(ModelVersion, job.model_version_id)
    asset = db.get(ModelAsset, version.model_id) if version else None
    if not asset or asset.workspace_id != run.workspace_id or asset.archived:
        raise Problem(409, "AGENT_TARGET_CHANGED", "部署模型已变化，未部署")
    expected = job.revision
    summary = {"服务": job.name, "草稿 ID": job.id, "修订": expected, "设备": job.device_kind,
               "模型": _model_info(asset, version), "配置": job.config,
               "效果": "进入平台正常部署队列。不创建 API 密钥或执行外部部署。"}
    if _approve(db, run, choice, summary):
        submit_job(db, settings, actor, job, expected, finalize=lambda item: _finish(
            db, actor, run, choice.tool, {"job": choice.job, "status": item.status},
            card=_card(item.name, "/runs/" + item.id, "部署已排队，尚未就绪")))


def _stop(db, actor, run, choice, job):
    from .direct_agent_tools import _approve
    if job.status in TERMINAL | {"stopping"}:
        _finish(db, actor, run, choice.tool, {"job": choice.job, "status": job.status, "reused": True})
        return commit(db)
    summary = {"任务": job.name, "类型": job.kind, "当前状态": job.status, "修订": job.revision,
               "效果": "取消草稿／排队，或停止正在运行的任务；不删除数据和产物。"}
    if _approve(db, run, choice, summary):
        stop_job(db, actor, job, expected=summary["修订"], finalize=lambda item: _finish(
            db, actor, run, choice.tool, {"job": choice.job, "status": item.status}))


def _invoke(db, actor, run, choice, job):
    from .adaptive_agent import _alias, _messages
    from .direct_agent_tools import _approve
    user = next((item for item in reversed(_messages(run)) if item["role"] == "user"), {})
    key = sha256(repr((user.get("key"), user.get("at"), job.id, choice.text)).encode()).hexdigest()
    for ref, item in run.memory["catalog"].items():
        if ref.startswith("C") and item.get("key") == key and db.get(ServiceCall, item["id"]):
            _finish(db, actor, run, choice.tool, {"call": ref, "status": "accepted", "reused": True})
            return commit(db)
    if job.status != "ready" or (job.snapshot or {}).get("task_type") == "image_classification":
        raise Problem(409, "SERVICE_NOT_READY", "仅支持就绪的本人文字推理服务")
    revision = job.revision
    summary = {"服务": job.name, "修订": revision, "输入": choice.text,
               "效果": "排队一次内部文字推理；不使用密钥、不外发预测结果。"}
    if not _approve(db, run, choice, summary):
        return
    def done(call):
        ref = _alias(run, "C", {"id": call.id, "job_id": job.id, "key": key})
        _finish(db, actor, run, choice.tool, {"call": ref, "status": "accepted"})
    create_call(db, actor, job, CallInput(text=choice.text), expected_revision=revision, finalize=done)


def _waiting(db, run, choice, continuing, ready):
    from .adaptive_agent import _event, _state
    until = datetime.fromisoformat(run.pending["until"]) if continuing else utcnow() + timedelta(hours=2)
    if ready or utcnow() >= until:
        return False
    if not continuing:
        run.pending = {"tool": choice.tool, "choice": choice.model_dump(mode="json", exclude={"progress"}),
                       "until": until.isoformat()}
        _event(run, "等待此工具的真实结果", tool=choice.tool)
    _state(run, "waiting_tool", 3)
    commit(db)
    return True


def execute(db, settings, actor, run, choice, *, continuing=False):
    tool = choice.tool
    if tool in {"update_profile", "create_workspace", "rename_workspace"}:
        return _account(db, actor, run, choice)
    if tool == "create_service":
        return _create(db, actor, run, choice)
    if tool == "observe_call":
        binding = _binding(run, choice.call)
        call = db.get(ServiceCall, binding.get("id")) if binding else None
        # Check against the current job and owner before reading a stored prediction.
        job = db.scalar(select(Job).where(Job.id == binding.get("job_id"), Job.workspace_id == run.workspace_id,
                                         Job.kind == "service", Job.created_by == actor.id)) if call else None
        if not call or not job or call.job_id != job.id or call.created_by != actor.id:
            raise Problem(404, "NOT_FOUND", "未找到本次会话发起的本人推理")
        if _waiting(db, run, choice, continuing, call.status != "pending"):
            return
        value = {"call": choice.call, "status": "wait_timeout" if call.status == "pending" else call.status}
        result = call.result or {}
        if call.status == "succeeded":
            # Predictions may themselves contain private input or training information.
            display = result.get("text", result.get("label"))
            detail = str(display)[:2000] if type(display) in (str, int) else "推理完成，可在服务页继续核对。"
        else:
            detail = "推理未完成，请查看服务详情。"
        _finish(db, actor, run, tool, value, card=_card(job.name, "/runs/" + job.id, detail))
        return commit(db)
    job = _job(db, actor, run, choice.job, service=(tool != "stop_run"),
               write=tool in {"deploy_service", "stop_run"})
    if tool == "deploy_service":
        return _deploy(db, settings, actor, run, choice, job)
    if tool == "stop_run":
        return _stop(db, actor, run, choice, job)
    if tool == "invoke_service":
        return _invoke(db, actor, run, choice, job)
    if tool == "observe_service":
        ready = job.status in TERMINAL | {"ready", "draft"}
        if _waiting(db, run, choice, continuing, ready):
            return
        status = job.status if ready else "wait_timeout"
        detail = {"ready": "服务已就绪", "wait_timeout": "等待超时，部署未被取消",
                  "draft": "尚未部署", "failed": "部署失败", "stopped": "服务已停止",
                  "cancelled": "部署已取消", "succeeded": "服务已结束"}.get(status, status)
        _finish(db, actor, run, tool, {"job": choice.job, "status": status,
                                      "task_type": (job.snapshot or {}).get("task_type")},
                card=_card(job.name, "/runs/" + job.id, detail))
        return commit(db)
    raise Problem(403, "AGENT_TOOL_NOT_OFFERED", "此会话未提供该工具")
