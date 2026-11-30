# Stage 38-1 多级代理 X-Forwarded-For 信任链复核（34-3/35-3 残留）：
# 核查结论——两处 nginx 模板（nginx-http.conf.template:25、
# nginx-https.conf.template:31）都用 `proxy_set_header X-Forwarded-For
# $remote_addr` 改写该头（不是追加），单网关拓扑下客户端发来的 XFF
# 会被丢弃、不存在可伪造的中间层；但网关前再加一层代理（CDN/前置代理）
# 后，$remote_addr 变成前置代理的地址，真实客户端 IP 会被改写丢掉，
# 且 client_ip() 仍取首项会把前置代理当成所有用户的来源 IP（与 34-3
# 之前网关内网地址进同一个单 IP 桶同一类问题）。本轮新增可信代理链
# 配置 MT_TRUSTED_PROXIES（逗号分隔的 IP/CIDR），配了之后 client_ip()
# 按链从右向左跳过可信代理、取首个不可信 IP；未配时保持 34-3 单跳口径。
import ipaddress
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from starlette.requests import Request

from conftest import PASSWORD
from model_platform.api.deps import client_ip
from model_platform.cli import bootstrap_admin, migrate
from model_platform.config import Settings
from model_platform.main import create_app
from model_platform.models import SessionToken, User

TRUSTED = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("192.0.2.0/24"),
    ipaddress.ip_network("198.51.100.0/24"),
)


def _request(*, forwarded=None, client=("127.0.0.1", 1234), trusted=None):
    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded is not None else []
    scope = {"type": "http", "method": "GET", "path": "/", "headers": headers}
    if client is not None:
        scope["client"] = client
    if trusted is not None:
        settings = SimpleNamespace(trusted_proxy_networks=tuple(trusted))
        scope["app"] = SimpleNamespace(state=SimpleNamespace(settings=settings))
    return Request(scope)


def test_chain_multi_level_takes_first_untrusted():
    # 链：客户端 203.0.113.7 → 代理 198.51.100.9 → 代理 192.0.2.5 →
    # 直连对端 10.0.0.1（可信）；从右向左跳过三个可信代理，取 203.0.113.7。
    request = _request(forwarded="203.0.113.7, 198.51.100.9, 192.0.2.5",
                       client=("10.0.0.1", 1234), trusted=TRUSTED)
    assert client_ip(request) == "203.0.113.7"


def test_chain_untrusted_peer_ignores_forwarded():
    # 直连对端 198.51.100.99 不在可信清单里：XFF 全不可信（客户端可伪造），
    # 直接取对端，不采信 XFF 里的 203.0.113.7。
    request = _request(forwarded="203.0.113.7",
                       client=("198.51.100.99", 1234), trusted=(ipaddress.ip_network("10.0.0.0/8"),))
    assert client_ip(request) == "198.51.100.99"


def test_chain_untrusted_middle_hop_not_trusted():
    # 链：客户端 203.0.113.7 → 不可信中间层 198.51.100.99 → 直连对端
    # 10.0.0.1（可信）；从右向左先遇到不可信的 198.51.100.99 即停，
    # 不采信它左边的 203.0.113.7（那是不可信中间层写的）。
    request = _request(forwarded="203.0.113.7, 198.51.100.99",
                       client=("10.0.0.1", 1234), trusted=(ipaddress.ip_network("10.0.0.0/8"),))
    assert client_ip(request) == "198.51.100.99"


def test_chain_single_hop_and_local_unchanged():
    # 配了可信代理后，单跳（网关直连）与本地直连行为与 34-3 一致。
    assert client_ip(_request(forwarded="203.0.113.7",
                              client=("10.0.0.1", 1234), trusted=TRUSTED)) == "203.0.113.7"
    # 无 XFF、直连对端不可信：取对端。
    assert client_ip(_request(client=("127.0.0.1", 1234), trusted=TRUSTED)) == "127.0.0.1"
    # 未配可信代理（请求未挂 app/settings）：仍是 34-3 首项口径。
    assert client_ip(_request(forwarded="203.0.113.7, 198.51.100.9")) == "203.0.113.7"


def test_chain_all_trusted_returns_leftmost():
    # 链上全部可信：最左端即第一跳代理看到的来源。
    request = _request(forwarded="203.0.113.7, 198.51.100.9",
                       client=("10.0.0.1", 1234),
                       trusted=TRUSTED + (ipaddress.ip_network("203.0.113.0/24"),))
    assert client_ip(request) == "203.0.113.7"


def test_chain_invalid_entries_skipped():
    # 非法项跳过：它既不能证明是可信代理，也不能作为客户端地址。
    request = _request(forwarded="203.0.113.7, not-an-ip",
                       client=("10.0.0.1", 1234), trusted=TRUSTED)
    assert client_ip(request) == "203.0.113.7"
    # 全部非法时回落直连对端（可信代理本身）。
    request = _request(forwarded="not-an-ip",
                       client=("10.0.0.1", 1234), trusted=TRUSTED)
    assert client_ip(request) == "10.0.0.1"
    # 直连对端不是合法 IP（如测试客户端 testclient）：XFF 全不可信，取对端。
    request = _request(forwarded="203.0.113.7",
                       client=("testclient", 1234), trusted=TRUSTED)
    assert client_ip(request) == "testclient"


def test_trusted_proxies_settings_parsing(tmp_path):
    settings = Settings(runtime_dir=tmp_path,
                        trusted_proxies="10.0.0.1, 10.0.1.0/24, 2001:db8::/32")
    assert settings.trusted_proxy_networks == (
        ipaddress.ip_network("10.0.0.1/32"),
        ipaddress.ip_network("10.0.1.0/24"),
        ipaddress.ip_network("2001:db8::/32"),
    )
    # 默认留空：无可信代理，单跳口径。
    assert Settings(runtime_dir=tmp_path).trusted_proxy_networks == ()
    # 非法值启动即报错（与 storage_scan_batch_size 同一口径）。
    with pytest.raises(ValueError, match="MT_TRUSTED_PROXIES"):
        Settings(runtime_dir=tmp_path, trusted_proxies="10.0.0.1, not-an-ip")


def _latest_session_ip(app, account="owner"):
    with app.state.sessions() as db:
        user = db.scalar(select(User).where(User.account == account))
        row = db.scalar(select(SessionToken).where(
            SessionToken.user_id == user.id).order_by(SessionToken.created_at.desc()))
        return row.id, row.client_ip


def _trusted_app(tmp_path):
    settings = Settings(runtime_dir=tmp_path,
                        trusted_proxies="10.0.0.0/8, 192.0.2.0/24")
    migrate(settings)
    bootstrap_admin(settings, "owner", "测试管理员", PASSWORD)
    return create_app(settings)


def test_login_multi_level_chain_records_client_ip(tmp_path):
    app = _trusted_app(tmp_path)
    try:
        with TestClient(app, client=("10.0.0.1", 41234)) as client:
            result = client.post("/api/v1/auth/login",
                                 json={"account": "owner", "password": PASSWORD},
                                 headers={"X-Forwarded-For": "203.0.113.7, 192.0.2.5"})
            assert result.status_code == 200, result.text
        _, recorded = _latest_session_ip(app)
        assert recorded == "203.0.113.7"
    finally:
        app.state.engine.dispose()


def test_rate_limit_bucket_uses_chain_client_ip(tmp_path):
    # 单 IP 桶阈值 5 次：链上客户端 203.0.113.7 连续 5 次失败后被锁；
    # 另一客户端 198.51.100.9（同一可信网关后）用正确密码登录不受影响；
    # 不可信对端伪造 XFF 冒充 203.0.113.7 时桶键仍是直连对端，不会
    # 污染 203.0.113.7 的桶、也锁不住真正的 203.0.113.7。
    app = _trusted_app(tmp_path)
    try:
        with TestClient(app, client=("10.0.0.1", 41234)) as client:
            for _ in range(5):
                result = client.post("/api/v1/auth/login",
                                     json={"account": "owner", "password": "wrong-password"},
                                     headers={"X-Forwarded-For": "203.0.113.7, 192.0.2.5"})
                assert result.status_code == 401, result.text
            blocked = client.post("/api/v1/auth/login",
                                  json={"account": "owner", "password": PASSWORD},
                                  headers={"X-Forwarded-For": "203.0.113.7, 192.0.2.5"})
            assert blocked.status_code == 429, blocked.text
            assert blocked.json()["error"]["code"] == "RATE_LIMITED"
            other = client.post("/api/v1/auth/login",
                                json={"account": "owner", "password": PASSWORD},
                                headers={"X-Forwarded-For": "198.51.100.9, 192.0.2.5"})
            assert other.status_code == 200, other.text
        with TestClient(app, client=("198.51.100.99", 41234)) as spoofed:
            forged = spoofed.post("/api/v1/auth/login",
                                  json={"account": "owner", "password": PASSWORD},
                                  headers={"X-Forwarded-For": "203.0.113.7"})
            # 桶键是直连对端 198.51.100.99（未被锁），登录成功；伪造的
            # XFF 未被采信，不会把失败算到 203.0.113.7 头上。
            assert forged.status_code == 200, forged.text
    finally:
        app.state.engine.dispose()
