from fastapi import APIRouter, Request, Response
from typing import Literal
from sqlalchemy import delete, func, select, update

from ..database import aware, new_id, utcnow
from ..errors import Problem, response
from ..models import SessionToken, User, UserGroup
from ..outputs import Envelope, GroupOut, PageEnvelope, UserOut
from ..permissions import require_admin
from ..schemas import GroupCreate, GroupPatch, UserCreate, UserPatch
from ..security import hash_password
from ..services.common import audit, commit, page_data, revision_update, search_query, serialize
from .deps import Actor, Db, Expected, Page, PageSize, Search

router = APIRouter(prefix="/api/v1/admin", tags=["用户与用户组"])


def check_group(db, group_id):
    if group_id and not db.get(UserGroup, group_id):
        raise Problem(422, "VALIDATION_ERROR", "用户组不存在")


@router.get("/users", response_model=PageEnvelope[UserOut])
def list_users(request: Request, actor: Actor, db: Db, page: Page = 1, page_size: PageSize = 20, q: Search = "", group_id: str | None = None,
               user_status: Literal["active", "disabled"] | None = None):
    require_admin(db, actor, "users.manage")
    query = select(User)
    if group_id:
        query = query.where(User.group_id == group_id)
    if user_status:
        query = query.where(User.active.is_(user_status == "active"))
    items, pagination = page_data(db, search_query(query, q, User.account, User.display_name), page, page_size)
    return response(request, items, pagination=pagination)


@router.get("/users/{user_id}", response_model=Envelope[UserOut])
def get_user(user_id: str, request: Request, actor: Actor, db: Db):
    # 会话页用户筛选下拉（stage 27-2）：只按输入取第一页用户时，仍需
    # 回显已选中的用户；单查一条不走分页。
    require_admin(db, actor, "users.manage")
    user = db.get(User, user_id)
    if user is None:
        raise Problem(404, "NOT_FOUND", "用户不存在")
    return response(request, serialize(user))


@router.post("/users", status_code=201, response_model=Envelope[UserOut])
def create_user(payload: UserCreate, request: Request, actor: Actor, db: Db):
    require_admin(db, actor, "users.manage")
    check_group(db, payload.group_id)
    values = payload.model_dump(exclude={"password"})
    user = User(id=new_id("usr"), password_hash=hash_password(payload.password), **values)
    db.add(user)
    audit(db, actor, "users.create", user.id)
    commit(db)
    return response(request, serialize(user))


@router.patch("/users/{user_id}", response_model=Envelope[UserOut])
def patch_user(user_id: str, payload: UserPatch, request: Request, output: Response,
               actor: Actor, db: Db, expected: Expected):
    require_admin(db, actor, "users.manage")
    user = db.get(User, user_id)
    if user is None:
        raise Problem(404, "NOT_FOUND", "用户不存在")
    values = payload.model_dump(exclude_unset=True)
    if "group_id" in values:
        check_group(db, values["group_id"])
    if user.active and user.is_admin and (values.get("active") is False or values.get("is_admin") is False):
        # SQLite 用写锁，PostgreSQL 按固定顺序锁住管理员行，保护跨账号约束。
        admins = (User.active.is_(True), User.is_admin.is_(True))
        if db.bind.dialect.name == "sqlite":
            db.execute(update(User).where(*admins).values(revision=User.revision)
                       .execution_options(synchronize_session=False))
        else:
            db.scalars(select(User).where(*admins).order_by(User.id).with_for_update()).all()
        count = db.scalar(select(func.count()).select_from(User).where(User.active.is_(True), User.is_admin.is_(True)))
        if count <= 1:
            raise Problem(409, "CONFLICT", "至少需要保留一个启用的管理员")
    revision_update(db, user, values, expected)
    if values.get("active") is False:
        db.execute(delete(SessionToken).where(SessionToken.user_id == user.id))
    audit(db, actor, "users.update", user.id)
    commit(db)
    output.headers["ETag"] = f'"{user.revision}"'
    return response(request, serialize(user))


@router.get("/sessions")
def list_sessions(request: Request, actor: Actor, db: Db, page: Page = 1, page_size: PageSize = 20,
                  q: Search = "", user_id: str | None = None):
    """管理员查看全部在线会话（stage 24-4 会话管理面，25-2 补筛选与搜索）。

    只列未过期会话：用户、登录时间、最后活跃时间、过期时间、客户端标识
    （登录 IP 与 User-Agent）与是否当前会话；按最后活跃时间倒序。
    支持按用户筛选（user_id 精确匹配）与按账号/姓名搜索（q，关联用户表
    左连接匹配，未关联到用户的会话只按 user_id 兜底展示）。
    """
    require_admin(db, actor, "users.manage")
    now = utcnow()
    base = select(SessionToken).outerjoin(User, User.id == SessionToken.user_id).where(SessionToken.expires_at > now)
    if user_id:
        base = base.where(SessionToken.user_id == user_id)
    base = search_query(base, q, User.account, User.display_name)
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    rows = db.scalars(
        base.order_by(SessionToken.last_active_at.desc().nulls_last(),
                      SessionToken.created_at.desc(), SessionToken.id.desc())
        .offset((page - 1) * page_size).limit(page_size)
    ).all()
    users = {user.id: user for user in db.scalars(
        select(User).where(User.id.in_({row.user_id for row in rows}))).all()} if rows else {}
    current_id = request.state.session_id
    items = [{
        "id": row.id,
        "user_id": row.user_id,
        "user_account": users[row.user_id].account if row.user_id in users else row.user_id,
        "user_display_name": users[row.user_id].display_name if row.user_id in users else row.user_id,
        "created_at": aware(row.created_at).isoformat(),
        "last_active_at": aware(row.last_active_at).isoformat() if row.last_active_at else None,
        "expires_at": aware(row.expires_at).isoformat(),
        "client_ip": row.client_ip,
        "client_agent": row.client_agent,
        "current": row.id == current_id,
    } for row in rows]
    return response(request, items, pagination={"page": page, "page_size": page_size, "total": total})


@router.delete("/sessions/{session_id}")
def revoke_session(request: Request, actor: Actor, db: Db, session_id: str):
    """管理员踢出指定会话（stage 24-4 会话管理面）。

    删除会话行后该会话下一次请求即 401，立即失效；不能踢出自己的当前
    会话（否则会把自己登出且失去操作上下文），踢自己请走个人会话页。
    """
    require_admin(db, actor, "users.manage")
    if session_id == request.state.session_id:
        raise Problem(409, "CANNOT_REVOKE_CURRENT_SESSION", "不能踢出当前会话")
    row = db.get(SessionToken, session_id)
    if row is None:
        raise Problem(404, "NOT_FOUND", "会话不存在")
    db.delete(row)
    audit(db, actor, "auth.session.admin_revoke", session_id)
    commit(db)
    return response(request, {"revoked": True})


@router.get("/groups", response_model=PageEnvelope[GroupOut])
def list_groups(request: Request, actor: Actor, db: Db, page: Page = 1, page_size: PageSize = 20, q: Search = ""):
    require_admin(db, actor, "groups.manage")
    items, pagination = page_data(db, search_query(select(UserGroup), q, UserGroup.name), page, page_size)
    return response(request, items, pagination=pagination)


@router.post("/groups", status_code=201, response_model=Envelope[GroupOut])
def create_group(payload: GroupCreate, request: Request, actor: Actor, db: Db):
    require_admin(db, actor, "groups.manage")
    group = UserGroup(id=new_id("grp"), **payload.model_dump())
    db.add(group)
    audit(db, actor, "groups.create", group.id)
    commit(db)
    return response(request, serialize(group))


@router.patch("/groups/{group_id}", response_model=Envelope[GroupOut])
def patch_group(group_id: str, payload: GroupPatch, request: Request, output: Response,
                actor: Actor, db: Db, expected: Expected):
    require_admin(db, actor, "groups.manage")
    group = db.get(UserGroup, group_id)
    if group is None:
        raise Problem(404, "NOT_FOUND", "用户组不存在")
    revision_update(db, group, payload.model_dump(exclude_unset=True), expected)
    audit(db, actor, "groups.update", group.id)
    commit(db)
    output.headers["ETag"] = f'"{group.revision}"'
    return response(request, serialize(group))
