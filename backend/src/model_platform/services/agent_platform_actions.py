"""Single-target platform mutations. Model chooses the next typed tool, never a URL."""
from hashlib import sha256

from sqlalchemy import select

from ..administration_schemas import ProfileInput
from ..database import utcnow
from ..errors import Problem
from ..job_models import Job, ServiceCall
from ..job_schemas import CallInput, JobInput
from ..models import Membership, ModelAsset, ModelVersion, User, Workspace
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
    "retry_run": ("models.read",),
    "submit_draft": ("models.read", "datasets.read", "training.read", "training.write"),
    "change_member_role": ("members.manage",),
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
    "retry_run": {"job": "已结束的本人任务 J/R；只创建重跑草稿"},
    "submit_draft": {"job": "本人已确认配置的训练或评估草稿 J/R"},
    "change_member_role": {"account": "用户给出的现有普通成员精确登录账号", "role": "viewer|editor|annotator"},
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
    if name in {"stop_run", "retry_run"}:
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


def _draft_preview(db, actor, run, job, payload):
    from .direct_agent_tools import _data_info, _model_info
    from .jobs import inputs
    if job.kind != "service":
        workspace_access(db, actor, run.workspace_id, "datasets.read")
    model, version, data, dataset = inputs(db, run.workspace_id, payload)
    return {"原任务": job.name, "类型": job.kind, "状态": job.status, "修订": job.revision,
            "模型": _model_info(model, version), "数据": _data_info(dataset, data) if data else "无",
            "设备": payload.device_kind, "设备 ID": payload.device_id, "节点 ID": payload.node_id,
            "模拟": payload.mock, "参数": payload.config.model_dump(mode="json")}


def _retry_or_submit(db, settings, actor, run, choice, job):
    from .direct_agent_tools import _approve
    from .adaptive_agent import _alias, _messages
    payload = JobInput(**{key: getattr(job, key) for key in JobInput.model_fields})
    if choice.tool == "submit_draft":
        if job.kind not in {"train", "evaluate"} or job.status != "draft":
            raise Problem(409, "INVALID_STATE", "只提交本人的训练或评估草稿；推理请使用部署工具")
        summary = {**_draft_preview(db, actor, run, job, payload), "效果": "按当前配置排队，不保证立即执行"}
        if _approve(db, run, choice, summary):
            submit_job(db, settings, actor, job, summary["修订"], finalize=lambda item: _finish(
                db, actor, run, choice.tool, {"job": choice.job, "kind": item.kind, "status": item.status}))
        return
    if job.status not in TERMINAL:
        raise Problem(409, "INVALID_STATE", "只有已结束任务可以重建草稿")
    from .direct_agent_tools import writes_enabled
    if job.kind != "service" and not writes_enabled(run):
        raise Problem(403, "AGENT_RUN_READ_ONLY", "本轮未授权提出训练或评估操作")
    original = next((item for item in reversed(_messages(run)) if item["role"] == "user"), {})
    key = sha256(repr((job.id, job.revision, original.get("key"), original.get("at"))).encode()).hexdigest()
    retries = dict(run.memory.get("retry_receipts", {}))
    if ref := retries.get(key):
        item = _job(db, actor, run, ref)
        _finish(db, actor, run, choice.tool, {"job": ref, "kind": job.kind, "status": item.status, "reused": True})
        return commit(db)
    summary = _draft_preview(db, actor, run, job, payload)
    payload.name = job.name[:92] + " · 重跑"
    summary.update({"新草稿名": payload.name, "效果": "复制配置生成重跑草稿，不提交、不改原任务"})
    if _approve(db, run, choice, summary):
        # Use the public service to preserve current workspace ACL and all input checks.
        # Lock the source revision in the same transaction as creation and the agent receipt.
        from sqlalchemy import update
        checked = db.execute(update(Job).where(Job.id == job.id, Job.revision == summary["修订"])
                             .values(revision=Job.revision).execution_options(synchronize_session=False))
        if checked.rowcount != 1:
            raise Problem(409, "AGENT_STALE_APPROVAL", "原任务已变化，未创建草稿")
        def done(item):
            ref = _alias(run, "R", {"id": item.id, "kind": item.kind})
            run.memory = {**run.memory, "retry_receipts": dict([*list(retries.items())[-31:], (key, ref)])}
            _finish(db, actor, run, choice.tool, {"job": ref, "kind": item.kind, "status": "draft"})
        create_job(db, actor, run.workspace_id, payload, finalize=done)


def _member_role(db, actor, run, choice):
    from sqlalchemy import update
    from .direct_agent_tools import _approve
    row = db.execute(select(User, Membership).join(Membership, Membership.user_id == User.id)
                     .where(Membership.workspace_id == run.workspace_id, User.account == choice.account.lower())).first()
    workspace = workspace_access(db, actor, run.workspace_id, "members.manage")
    if row is None or not row.User.active:
        raise Problem(404, "NOT_FOUND", "请给出本空间已启用的现有成员登录账号")
    member, person = row.Membership, row.User
    if person.id in {actor.id, workspace.owner_id} or person.is_admin or member.role not in {"editor", "viewer", "annotator"}:
        raise Problem(403, "AGENT_MEMBER_PROTECTED", "不能变更本人、所有者或管理员的角色")
    if member.role == choice.role:
        _finish(db, actor, run, choice.tool, {"status": "unchanged"})
        return commit(db)
    summary = {"账号": person.account, "显示名": person.display_name, "目标 ID": person.id, "账号修订": person.revision,
               "原角色": member.role, "新角色": choice.role, "空间修订": workspace.revision,
               "效果": "只改变本空间这个普通成员的角色，不修改配额、凭据或全局权限"}
    if not _approve(db, run, choice, summary):
        return
    # Keep the scoped membership change atomic against account/ownership edits and
    # normal writes to the existing membership. It cannot create or transfer membership.
    where = ((Workspace.id == workspace.id, Workspace.revision == summary["空间修订"], Workspace.owner_id != person.id),
             (User.id == person.id, User.revision == summary["账号修订"], User.active.is_(True), User.is_admin.is_(False)),
             (Membership.workspace_id == workspace.id, Membership.user_id == person.id, Membership.role == summary["原角色"]))
    writers = (update(Workspace).where(*where[0]).values(revision=Workspace.revision),
               update(User).where(*where[1]).values(revision=User.revision))
    for statement in writers:
        if db.execute(statement.execution_options(synchronize_session=False)).rowcount != 1:
            raise Problem(409, "AGENT_STALE_APPROVAL", "目标身份或角色已更改，没有修改成员")
    # Issue the same membership authorization again after locking the target
    # workspace. Refresh objects cached during offer/approval checking.
    db.expire_all()
    workspace_access(db, actor, run.workspace_id, "members.manage")
    changed = db.execute(update(Membership).where(*where[2]).values(role=choice.role)
                         .execution_options(synchronize_session=False))
    if changed.rowcount != 1:
        raise Problem(409, "AGENT_STALE_APPROVAL", "目标角色已更改，没有修改成员")
    audit(db, actor, "members.update", person.id, workspace.id)
    _finish(db, actor, run, choice.tool, {"status": "updated"},
            card=_card(person.display_name, detail="普通成员角色已更新：" + choice.role))
    commit(db)


def _waiting(db, run, choice, continuing, ready):
    from .adaptive_agent import _observation_wait
    outcome = _observation_wait(run, choice, continuing, ready, detail="平台推理或部署尚未结束")
    if outcome is None:
        commit(db)
    return outcome


def execute(db, settings, actor, run, choice, *, continuing=False):
    tool = choice.tool
    if tool in {"update_profile", "create_workspace", "rename_workspace"}:
        return _account(db, actor, run, choice)
    if tool == "change_member_role":
        return _member_role(db, actor, run, choice)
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
        outcome = _waiting(db, run, choice, continuing, call.status != "pending")
        if outcome is None:
            return
        value = {"call": choice.call, "status": ("wait_timeout" if outcome == "deadline" else "pending")
                 if call.status == "pending" else call.status}
        if call.status == "pending":
            value.update(call_status=call.status, wait_outcome=outcome)
        result = call.result or {}
        if call.status == "succeeded":
            # Predictions may themselves contain private input or training information.
            display = result.get("text", result.get("label"))
            detail = str(display)[:2000] if type(display) in (str, int) else "推理完成，可在服务页继续核对。"
        else:
            detail = "推理未完成，请查看服务详情。"
        _finish(db, actor, run, tool, value, card=_card(job.name, "/runs/" + job.id, detail))
        return commit(db)
    job = _job(db, actor, run, choice.job, service=tool in {"deploy_service", "invoke_service", "observe_service"},
               write=tool in {"deploy_service", "stop_run", "retry_run", "submit_draft"})
    if tool == "deploy_service":
        return _deploy(db, settings, actor, run, choice, job)
    if tool in {"retry_run", "submit_draft"}:
        return _retry_or_submit(db, settings, actor, run, choice, job)
    if tool == "stop_run":
        return _stop(db, actor, run, choice, job)
    if tool == "invoke_service":
        return _invoke(db, actor, run, choice, job)
    if tool == "observe_service":
        ready = job.status in TERMINAL | {"ready", "draft"}
        outcome = _waiting(db, run, choice, continuing, ready)
        if outcome is None:
            return
        status = job.status if ready else ("wait_timeout" if outcome == "deadline" else "pending")
        detail = {"ready": "服务已就绪", "wait_timeout": "等待超时，部署未被取消",
                  "pending": "部署尚未结束，本次观察已返回", "draft": "尚未部署", "failed": "部署失败", "stopped": "服务已停止",
                  "cancelled": "部署已取消", "succeeded": "服务已结束"}.get(status, status)
        _finish(db, actor, run, tool, {"job": choice.job, "status": status,
                                      "task_type": (job.snapshot or {}).get("task_type"),
                                      **({"job_status": job.status, "wait_outcome": outcome} if not ready else {})},
                card=_card(job.name, "/runs/" + job.id, detail))
        return commit(db)
    raise Problem(403, "AGENT_TOOL_NOT_OFFERED", "此会话未提供该工具")
