import hmac
import ipaddress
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


def _trusted_proxy_networks(request: Request) -> tuple:
    """从 app.state.settings 取可信代理网段（stage 38-1）；请求未挂
    app/settings（如单元测试的裸 Request）时返回空元组，即 34-3 单跳口径。"""
    app = request.scope.get("app")
    settings = getattr(getattr(app, "state", None), "settings", None)
    return tuple(getattr(settings, "trusted_proxy_networks", ()) or ())


def client_ip(request: Request) -> str:
    """取客户端 IP（stage 34-3 单跳口径 + stage 38-1 信任链口径）：
    未配 MT_TRUSTED_PROXIES 时保持 34-3 行为——网关两处 nginx 模板已把
    X-Forwarded-For 改写为直连来源 IP（`proxy_set_header X-Forwarded-For
    $remote_addr`，只有一跳，可信），优先取其首项；缺失或首项不是合法
    IP 时回落 request.client.host；都没有时返回 "unknown"。配了可信代理
    后按信任链取：链 = XFF 各项 + 直连对端，从右向左走，跳过可信代理，
    首个不可信项即客户端 IP；直连对端本身不可信时 XFF 全不可信，直接
    取对端；链上全部可信时取最左端；非法项跳过（既不可信、也不可作
    客户端地址）。登录记录、60 秒节流活跃刷新与登录限流单 IP 桶共用
    这一口径。"""
    forwarded = request.headers.get("x-forwarded-for")
    peer = request.client.host if request.client else None
    trusted = _trusted_proxy_networks(request)
    if not trusted:
        if forwarded:
            first = forwarded.split(",")[0].strip()
            if first:
                try:
                    ipaddress.ip_address(first)
                except ValueError:
                    pass
                else:
                    return first
        return peer or "unknown"
    chain = []
    if forwarded:
        for item in forwarded.split(","):
            item = item.strip()
            if not item:
                continue
            try:
                chain.append(ipaddress.ip_address(item))
            except ValueError:
                # 非法项跳过：它既不能证明是可信代理，也不能作为客户端地址。
                continue
    if peer is not None:
        try:
            chain.append(ipaddress.ip_address(peer))
        except ValueError:
            # 直连对端不是合法 IP（如测试客户端 testclient）：它不在可信
            # 代理里，XFF 全不可信，直接取对端（与 34-3 回落口径一致）。
            return peer
    for hop in reversed(chain):
        if not any(hop in network for network in trusted):
            return str(hop)
    if chain:
        # 链上全部可信：最左端即第一跳代理看到的来源。
        return str(chain[0])
    return peer or "unknown"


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
        # 最新客户端；与登录时同一口径（IP 取 client_ip()，UA 截断 300 字符）。
        token.last_active_at = utcnow()
        token.client_ip = client_ip(request)
        token.client_agent = (request.headers.get("user-agent") or "")[:300] or None
        db.commit()
    else:
        # stage 35-3：节流期内客户端标识变化时即时更新（IP/UA 换了不等下一次
        # 刷新才可见）；未变化时不写库，last_active_at 仍按 60 秒节流。
        current_ip = client_ip(request)
        current_agent = (request.headers.get("user-agent") or "")[:300] or None
        if token.client_ip != current_ip or token.client_agent != current_agent:
            token.client_ip = current_ip
            token.client_agent = current_agent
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
