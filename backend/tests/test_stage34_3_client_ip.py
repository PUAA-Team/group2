# Stage 34-3 客户端 IP 改读 X-Forwarded-For（26-5 残留）：
# 网关两处 nginx 模板已把 X-Forwarded-For 改写为直连来源 IP（单跳，可信），
# 后端共享取 IP 口径 client_ip() 优先取其首项，缺失/非法时回落
# request.client.host；登录记录、60 秒节流活跃刷新与登录限流单 IP 桶
# 共用这一口径，会话页不再显示网关内网地址。
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select
from starlette.requests import Request

from conftest import PASSWORD
from model_platform.api.deps import client_ip
from model_platform.database import aware, utcnow
from model_platform.models import SessionToken, User


def _request(*, forwarded=None, client=("127.0.0.1", 1234)):
    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded is not None else []
    scope = {"type": "http", "method": "GET", "path": "/", "headers": headers}
    if client is not None:
        scope["client"] = client
    return Request(scope)


def test_client_ip_prefers_forwarded_header():
    assert client_ip(_request(forwarded="203.0.113.7")) == "203.0.113.7"
    # IPv6 首项同样合法。
    assert client_ip(_request(forwarded="2001:db8::1")) == "2001:db8::1"


def test_client_ip_multi_value_takes_first():
    assert client_ip(_request(forwarded="203.0.113.7, 198.51.100.9")) == "203.0.113.7"
    assert client_ip(_request(forwarded="  203.0.113.7  , 198.51.100.9")) == "203.0.113.7"


def test_client_ip_invalid_falls_back_to_direct():
    # 非法首项回落直连 IP，不取后项（后项未经网关改写，不可信）。
    assert client_ip(_request(forwarded="not-an-ip, 198.51.100.9")) == "127.0.0.1"
    # 首项为空同样回落。
    assert client_ip(_request(forwarded=", 198.51.100.9")) == "127.0.0.1"
    assert client_ip(_request(forwarded="999.999.999.999")) == "127.0.0.1"


def test_client_ip_no_header_falls_back():
    assert client_ip(_request()) == "127.0.0.1"
    assert client_ip(_request(forwarded=None, client=None)) == "unknown"


def _latest_session_ip(app, account="owner"):
    with app.state.sessions() as db:
        user = db.scalar(select(User).where(User.account == account))
        row = db.scalar(select(SessionToken).where(
            SessionToken.user_id == user.id).order_by(SessionToken.created_at.desc()))
        return row.id, row.client_ip


def test_login_records_forwarded_ip(app):
    with TestClient(app) as client:
        result = client.post("/api/v1/auth/login",
                             json={"account": "owner", "password": PASSWORD},
                             headers={"X-Forwarded-For": "203.0.113.7"})
        assert result.status_code == 200, result.text
    _, recorded = _latest_session_ip(app)
    assert recorded == "203.0.113.7"


def test_login_without_header_records_direct_ip(app):
    with TestClient(app) as client:
        result = client.post("/api/v1/auth/login",
                             json={"account": "owner", "password": PASSWORD})
        assert result.status_code == 200, result.text
    _, recorded = _latest_session_ip(app)
    assert recorded == "testclient"


def test_login_invalid_forwarded_falls_back(app):
    with TestClient(app) as client:
        result = client.post("/api/v1/auth/login",
                             json={"account": "owner", "password": PASSWORD},
                             headers={"X-Forwarded-For": "not-an-ip"})
        assert result.status_code == 200, result.text
    _, recorded = _latest_session_ip(app)
    assert recorded == "testclient"


def test_refresh_updates_forwarded_ip(app, admin):
    session_id, _ = _latest_session_ip(app)
    with app.state.sessions() as db:
        row = db.get(SessionToken, session_id)
        row.last_active_at = utcnow() - timedelta(hours=2)
        row.client_ip = "10.0.0.1"
        db.commit()
    assert admin.get("/api/v1/auth/session",
                     headers={"X-Forwarded-For": "203.0.113.7"}).status_code == 200
    with app.state.sessions() as db:
        row = db.get(SessionToken, session_id)
        assert row.client_ip == "203.0.113.7"
        assert (utcnow() - aware(row.last_active_at)).total_seconds() < 60


def test_ip_rate_limit_bucket_uses_forwarded_ip(app):
    # 单 IP 桶阈值 5 次：同一转发 IP 连续 5 次失败后被锁，该 IP 再用正确
    # 密码登录仍 429；换一个转发 IP 用正确密码登录不受影响。
    with TestClient(app) as client:
        for _ in range(5):
            result = client.post("/api/v1/auth/login",
                                 json={"account": "owner", "password": "wrong-password"},
                                 headers={"X-Forwarded-For": "203.0.113.7"})
            assert result.status_code == 401, result.text
        blocked = client.post("/api/v1/auth/login",
                              json={"account": "owner", "password": PASSWORD},
                              headers={"X-Forwarded-For": "203.0.113.7"})
        assert blocked.status_code == 429, blocked.text
        assert blocked.json()["error"]["code"] == "RATE_LIMITED"
        other = client.post("/api/v1/auth/login",
                            json={"account": "owner", "password": PASSWORD},
                            headers={"X-Forwarded-For": "198.51.100.9"})
        assert other.status_code == 200, other.text
