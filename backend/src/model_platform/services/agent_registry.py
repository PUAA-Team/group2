"""助手的固定操作菜单；按使用者真实业务权限、范围和风险逐项检查。"""
from dataclasses import dataclass

from sqlalchemy import func, select

from ..database import utcnow
from ..errors import Problem
from ..job_models import Job
from ..models import Membership, User, Workspace
from ..permissions import ACTIONS, require_admin, visible_workspaces, workspace_access
from .agent_tools import query_tool
from .common import audit, commit


@dataclass(frozen=True)
class Operation:
    label: str
    action: str
    risk: str = "read"
    admin: bool = False
    path: str = ""


OPS = {
    "recent": Operation("最近训练", "training.read"),
    "active": Operation("进行中训练", "training.read"),
    "queued": Operation("排队中的训练", "training.read"),
    "failed": Operation("失败训练", "training.read"),
    "succeeded": Operation("已完成训练", "training.read"),
    "detail": Operation("指定的本人训练详情", "training.read", "detail"),
    "resources": Operation("训练资源", "resources.read"),
    "datasets": Operation("可用数据集版本", "datasets.read"),
    "models": Operation("模型版本", "models.read"),
    "evaluations": Operation("本人评估与指标", "training.read"),
    "services": Operation("本人推理服务状态", "services.read"),
    "profile": Operation("本人资料", "assistants.use"),
    "workspaces": Operation("本人可见空间", "assistants.use"),
    "workspace": Operation("当前工作空间", "assistants.use", "read", path="/space"),
    "members": Operation("本空间成员与角色", "members.manage", "management", path="/space?tab=manage"),
    "users": Operation("本空间用户状态", "users.manage", "management", admin=True, path="/admin/users"),
    "permissions": Operation("本人在本空间的有效权限", "assistants.use", "management", path="/space"),
    "local_import": Operation("打开本地数据集导入", "datasets.write", "navigate", path="/datasets/new"),
    "hf_import": Operation("打开 Hugging Face 数据导入", "datasets.write", "navigate", path="/datasets/new?source=hf"),
    "data_process": Operation("打开数据处理", "datasets.write", "navigate", path="/data-operations"),
    "manage_members": Operation("打开成员与权限管理", "members.manage", "navigate", path="/space?tab=manage"),
    "manage_users": Operation("打开平台用户管理", "users.manage", "navigate", admin=True, path="/admin/users"),
    "manage_workspace": Operation("打开本空间管理", "members.manage", "navigate", path="/space?tab=manage"),
}
ALLOWED_LIMIT = 10


def check_access(db, actor, workspace_id, tool, target=""):
    space = workspace_access(db, actor, workspace_id, "assistants.use")
    operation = OPS[tool]
    if operation.admin:
        require_admin(db, actor, operation.action)
    elif operation.action != "assistants.use":
        workspace_access(db, actor, workspace_id, operation.action)
    if tool == "detail":
        job = db.scalar(select(Job.id).where(Job.id == target, Job.workspace_id == workspace_id,
                                             Job.created_by == actor.id, Job.kind == "train"))
        if not job:
            raise Problem(404, "NOT_FOUND", "没有找到本人在本空间创建的训练")
    return space, operation


def entry(tool):
    operation = OPS[tool]
    return {"tool": tool, "label": operation.label, "risk": operation.risk, "limit": ALLOWED_LIMIT,
            "action": operation.action}


def enabled_operations(db, actor, workspace_id):
    enabled = []
    for tool in OPS:
        if tool == "detail":
            continue
        try:
            check_access(db, actor, workspace_id, tool)
        except Problem:
            continue
        enabled.append(entry(tool))
    return enabled


def run_query(db, settings, actor, workspace_id, payload, space, operation, *, persist=True):
    if payload.tool in {"recent", "active", "queued", "failed", "succeeded", "detail",
                        "resources", "datasets", "models", "evaluations", "services"}:
        return query_tool(db, settings, actor, workspace_id, payload, persist=persist)
    rows, total = [], 0
    if payload.tool == "profile":
        rows = [{"label": actor.display_name, "value": "登录账号：" + actor.account}]
        total = 1
    elif payload.tool == "workspaces":
        query = visible_workspaces(db, actor)
        total = db.scalar(select(func.count()).select_from(query.subquery()))
        rows = [{"label": row.name, "value": ("当前空间 · " if row.id == workspace_id else "")
                 + ("本人所有" if row.owner_id == actor.id else "可访问")}
                for row in db.scalars(query.order_by(Workspace.name, Workspace.id).limit(payload.limit))]
    elif payload.tool == "workspace":
        member = db.get(Membership, (workspace_id, actor.id))
        rows = [{"label": space.name, "value": "空间所有者" if space.owner_id == actor.id else
                 (member.role if member else "平台管理员")}]
        total = 1
    elif payload.tool == "permissions":
        # 与业务接口同一个访问检查；标注员、管理员角色和 deny 的结果与服务器保持一致。
        names = []
        for item in sorted(ACTIONS):
            try:
                if item in {"users.manage", "groups.manage", "settings.manage", "audit.read"}:
                    require_admin(db, actor, item)
                else:
                    workspace_access(db, actor, workspace_id, item)
                names.append(item)
            except Problem:
                continue
        rows = [{"label": item, "value": "已授权"} for item in names[:payload.limit]]
        total = len(names)
    elif payload.tool in {"members", "users"}:
        query = select(User.display_name, User.active, Membership.role).join(
            Membership, User.id == Membership.user_id).where(Membership.workspace_id == workspace_id)
        total = db.scalar(select(func.count()).select_from(query.subquery()))
        rows = [{"label": row.display_name, "value": row.role if row.active else row.role + " · 停用"}
                for row in db.execute(query.order_by(User.display_name, User.id).limit(payload.limit))]
    audit(db, actor, "agent." + payload.tool, f"{len(rows)}/{total}", workspace_id)
    if persist:
        commit(db)
    return {"tool": payload.tool, "rows": rows, "total": total, "observed_at": utcnow().isoformat(),
            "local_display": True, "path": operation.path, "label": operation.label}


# 不能通过普通对话查询接口调用这些工具；只由已持久化的工作流调用。
WORKFLOW_OPS = {
    "workflow_inspect": ("检查实验数据与模型版本", ("datasets.read", "models.read", "training.read")),
    "workflow_prepare": ("生成本地清洗或划分候选", ("datasets.read", "datasets.write")),
    "planner_data": ("智能体查询可用数据版本", ("datasets.read",)),
    "planner_models": ("智能体查询可用模型版本", ("models.read",)),
    "planner_resources": ("智能体查询授权训练资源", ("resources.read",)),
    "planner_services": ("智能体查询本人推理服务", ("services.read",)),
    "planner_members": ("智能体查询本空间加入申请", ("members.manage",)),
    "planner_jobs": ("智能体查询本人任务与结果", ("training.read",)),
    "planner_observe": ("智能体读取本人实验回执", ("training.read", "datasets.read", "models.read")),
}


def workflow_access(db, actor, workspace_id, tool):
    workspace_access(db, actor, workspace_id, "assistants.use")
    for action in WORKFLOW_OPS[tool][1]:
        workspace_access(db, actor, workspace_id, action)


def workflow_grant_entries(db, actor, workspace_id):
    values = []
    for tool, (label, actions) in WORKFLOW_OPS.items():
        try:
            workflow_access(db, actor, workspace_id, tool)
        except Problem:
            continue
        values.append({"tool": tool, "label": label, "risk": "workflow", "limit": 1, "action": actions[0]})
    return values
