import hmac
from typing import Annotated

from fastapi import Depends, Header, Query, Request, Security
from fastapi.security import APIKeyCookie
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import aware, get_db, utcnow
from ..errors import Problem
from ..models import SessionToken, User
from ..security import csrf_token, digest

# 会话活跃时间刷新节流（stage 24-4）：60 秒内只写一次，避免每个请求都写库。
_SESSION_TOUCH_SECONDS = 60

Db = Annotated[Session, Depends(get_db)]
Page = Annotated[int, Query(ge=1)]
PageSize = Annotated[int, Query(ge=1, le=100)]
Search = Annotated[str, Query(max_length=100)]


session_cookie = APIKeyCookie(name="mt_session", auto_error=False)


def current_user(request: Request, db: Db,
                 raw_cookie: Annotated[str | None, Security(session_cookie)],
                 csrf_header: Annotated[str | None, Header(alias="X-CSRF-Token")] = None):
    raw = raw_cookie or ""
    token = db.scalar(select(SessionToken).where(SessionToken.token_digest == digest(raw))) if raw else None
    user = db.get(User, token.user_id) if token else None
    if token is None or aware(token.expires_at) <= utcnow() or user is None or not user.active:
        raise Problem(401, "UNAUTHENTICATED", "请重新登录")
    request.state.actor_id = user.id
    last_active = aware(token.last_active_at) if token.last_active_at else None
    if last_active is None or (utcnow() - last_active).total_seconds() >= _SESSION_TOUCH_SECONDS:
        # 只刷新活跃时间，不碰业务事务：即使后续处理失败，本次访问仍算活跃。
        # 同步刷新客户端标识（stage 26-5）：IP/UA 变化后管理端会话页能看到
        # 最新客户端；与登录时同一口径（IP 取 request.client.host，UA 截断 300 字符）。
        # 节流期内不写库，客户端标识也不更新。
        token.last_active_at = utcnow()
        token.client_ip = request.client.host if request.client else "unknown"
        token.client_agent = (request.headers.get("user-agent") or "")[:300] or None
        db.commit()
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        secret = request.app.state.settings.resolved_csrf_secret
        if not hmac.compare_digest(csrf_header or "", csrf_token(raw, secret)):
            raise Problem(403, "CSRF_FAILED", "请求校验失败，请刷新后重试")
    request.state.session_id = token.id
    return user


Actor = Annotated[User, Depends(current_user)]


def expected_revision(if_match: Annotated[str | None, Header()] = None):
    if if_match is None:
        raise Problem(428, "PRECONDITION_REQUIRED", "此操作需要 If-Match")
    value = if_match.strip('"')
    if not value.isdigit() or int(value) < 1:
        raise Problem(400, "INVALID_REQUEST", "If-Match 格式无效")
    return int(value)


Expected = Annotated[int, Depends(expected_revision)]
