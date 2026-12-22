"""Actor-bound, exact-account space membership changes; never handles invitation secrets."""
from sqlalchemy import delete, select, update

from ..administration_models import WorkspaceInvite, WorkspaceJoinRequest
from ..errors import Problem
from ..models import Membership, User, Workspace
from ..permissions import workspace_access
from .common import audit, commit
from .workspace_invites import review_join_request

ACTIONS = dict.fromkeys(("add_workspace_member", "remove_workspace_member", "list_workspace_joins",
                         "review_workspace_join"), ("members.manage",))
WRITE = set(ACTIONS) - {"list_workspace_joins"}
TOOLS = {
    "add_workspace_member": {"account": "现有平台用户的精确账号", "role": "viewer|editor|annotator，不对外发送邮件"},
    "remove_workspace_member": {"account": "当前空间普通成员精确账号，不移除管理员"},
    "list_workspace_joins": {},
    "review_workspace_join": {"account": "已有加入申请的精确账号，必须唯一", "decision": "approve|reject"},
}


def _finish(db, actor, run, tool, result, rows=None):
    from .adaptive_agent import _observe
    card = {"kind": "platform", "title": "本空间成员", "rows": rows} if rows is not None else None
    _observe(run, tool, result, card=card)
    audit(db, actor, "agent.adaptive.tool." + tool, run.id, run.workspace_id)


def _requests(db, space, account=None):
    query = (select(WorkspaceJoinRequest, User).join(User, User.id == WorkspaceJoinRequest.user_id)
             .where(WorkspaceJoinRequest.workspace_id == space.id, WorkspaceJoinRequest.status == "pending"))
    if account:
        query = query.where(User.account == account.lower())
    return db.execute(query.order_by(WorkspaceJoinRequest.created_at.desc(), WorkspaceJoinRequest.id).limit(11)).all()


def _list(db, actor, run, choice, space):
    rows = _requests(db, space)
    result = {"shown": min(len(rows), 10), "truncated": len(rows) > 10}
    _finish(db, actor, run, choice.tool, result, [
        {"ref": str(i), "path": "", "title": item.User.display_name,
         "detail": item.User.account + " · " + item.WorkspaceJoinRequest.requested_role}
        for i, item in enumerate(rows[:10], 1)])
    commit(db)


def _lock(db, actor, space, target, summary):
    ownership = update(Workspace).where(Workspace.id == space.id, Workspace.revision == summary["空间修订"],
                                       Workspace.owner_id != target.id).values(revision=Workspace.revision)
    identity = update(User).where(User.id == target.id, User.revision == summary["账号修订"],
                                  User.active.is_(True), User.is_admin.is_(False)).values(revision=User.revision)
    for statement in (ownership, identity):
        if db.execute(statement.execution_options(synchronize_session=False)).rowcount != 1:
            raise Problem(409, "AGENT_STALE_APPROVAL", "空间或账号已发生变化，未执行")
    db.expire_all()
    workspace_access(db, actor, space.id, "members.manage")


def _target(space, actor, member, person):
    if (not person or not person.active or person.id in {actor.id, space.owner_id}
            or person.is_admin or (member and member.role not in {"viewer", "editor", "annotator"})):
        raise Problem(403, "AGENT_MEMBER_PROTECTED", "只操作当前空间的启用普通用户，不操作本人、所有者或管理员")


def _summary(space, user):
    return {"账号": user.account, "显示名": user.display_name, "目标 ID": user.id,
            "账号修订": user.revision, "空间修订": space.revision, "当前空间": space.name}


def _review(db, actor, run, choice, space):
    from .direct_agent_tools import _approve
    matches = _requests(db, space, choice.account)
    if len(matches) != 1:
        raise Problem(409, "TARGET_NOT_UNIQUE", "需要一条明确的待审核申请，不会替你猜测")
    request, person = matches[0]
    existing = db.get(Membership, (space.id, person.id))
    _target(space, actor, existing, person)
    invite = db.get(WorkspaceInvite, request.invite_id)
    if not invite or invite.workspace_id != space.id or request.requested_role not in {"viewer", "editor"}:
        raise Problem(409, "AGENT_TARGET_CHANGED", "申请来源或角色不符合范围")
    summary = {**_summary(space, person), "申请 ID": request.id, "申请角色": request.requested_role,
               "处理": choice.decision, "效果": "只处理这一条平台加入申请，不发送外部消息"}
    if _approve(db, run, choice, summary):
        _lock(db, actor, space, person, summary)
        review_join_request(db, actor, space.id, request.id, choice.decision,
                            finalize=lambda item: _finish(db, actor, run, choice.tool, {"status": item.status}))


def _member(db, actor, run, choice, space):
    from .direct_agent_tools import _approve
    person = db.scalar(select(User).where(User.account == choice.account.lower()))
    member = db.get(Membership, (space.id, person.id)) if person else None
    _target(space, actor, member, person)
    add = choice.tool == "add_workspace_member"
    if (add and not choice.role) or (not add and choice.role):
        raise Problem(422, "INVALID_INPUT", "添加时提供普通角色；移除时不填写角色")
    if (add and member) or (not add and not member):
        raise Problem(409, "INVALID_STATE", "用户已是成员或待移除用户不在当前空间，请先核对")
    summary = {**_summary(space, person), "角色": choice.role if add else member.role, "效果":
        "仅添加这个已有平台用户，不创建或发送邀请码" if add else "只移除这个普通成员，不删除资源"}
    if not _approve(db, run, choice, summary):
        return
    _lock(db, actor, space, person, summary)
    pair = (space.id, person.id)
    if add:
        if db.get(Membership, pair):
            raise Problem(409, "AGENT_STALE_APPROVAL", "成员已存在，未修改")
        db.add(Membership(workspace_id=pair[0], user_id=pair[1], role=choice.role))
    else:
        result = db.execute(delete(Membership).where(Membership.workspace_id == pair[0],
            Membership.user_id == pair[1], Membership.role == summary["角色"]))
        if result.rowcount != 1:
            raise Problem(409, "AGENT_STALE_APPROVAL", "成员角色已变化，未移除")
    audit(db, actor, "members.update" if add else "members.remove", person.id, space.id)
    _finish(db, actor, run, choice.tool, {"status": "added" if add else "removed"})
    commit(db)


def execute(db, actor, run, choice):
    space = workspace_access(db, actor, run.workspace_id, "members.manage")
    if choice.tool == "list_workspace_joins":
        return _list(db, actor, run, choice, space)
    if choice.tool == "review_workspace_join":
        return _review(db, actor, run, choice, space)
    return _member(db, actor, run, choice, space)
