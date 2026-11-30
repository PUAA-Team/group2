"""Stage 39-1：生产网关健康检查探针改走 HTTPS（38-2 生产侧观察）。

生产网关 `model-platform-gateway-1` 在 `docker ps` 里显示 `(unhealthy)`，
健康检查失败 2 万余次、探针报错均为 `wget: server returned error:
HTTP/1.1 400 Bad Request`；但生产 5488 仍正常返回 200，不是线上故障。
原因是健康检查用明文 HTTP 探 `http://127.0.0.1:8080/readyz`，而网关在
HTTPS 配置下 `listen 8080 ssl`，明文请求打到 TLS 端口固定返回 400——
探针写法与入口协议不一致，自部署起就一直失败。

修复：探针先走 HTTPS（自签证书用 `--no-check-certificate`，不校验），
失败再走 HTTP 兜底——证书签发前 / 纯 HTTP 部署仍用明文模板，兜底不能删。
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "deploy" / "server"


def read(path):
    return path.read_text(encoding="utf-8")


def service_block(text, name):
    """按缩进取出 compose.yaml 里某服务的配置块。"""
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if re.match(rf"^  {name}:", line))
    end = next((i for i in range(start + 1, len(lines))
                if re.match(r"^  \S", lines[i]) or re.match(r"^\S", lines[i])), len(lines))
    return "\n".join(lines[start:end])


def _healthcheck_test():
    gateway = service_block(read(DEPLOY / "compose.yaml"), "gateway")
    assert "healthcheck:" in gateway
    line = next(line for line in gateway.splitlines() if "test:" in line)
    return gateway, line


def test_gateway_healthcheck_probes_https_first_with_http_fallback():
    gateway, line = _healthcheck_test()
    # alpine 镜像只有 wget，没有 curl；探针仍走 /readyz。
    assert "wget" in line and "/readyz" in line
    assert "curl" not in gateway
    # 生产是 HTTPS 入口：先探 HTTPS，自签证书不校验。
    assert "https://127.0.0.1:8080/readyz" in line
    assert "--no-check-certificate" in line
    # 证书签发前 / 纯 HTTP 部署仍用明文模板：HTTPS 失败时兜底走 HTTP。
    assert "||" in line
    assert "http://127.0.0.1:8080/readyz" in line
    # 顺序：HTTPS 在前、HTTP 兜底在后；不再是单一明文探针。
    assert line.index("https://") < line.index("||") < line.index("http://")
    assert '["CMD", "wget"' not in line, "单条明文探针是本次要修掉的写法"


def test_gateway_healthcheck_matches_listener_protocol():
    https = read(DEPLOY / "nginx-https.conf.template")
    http = read(DEPLOY / "nginx-http.conf.template")
    # 两处模板的监听协议：生产 HTTPS 模板 8080 走 TLS，签发前 HTTP 模板走明文。
    assert re.search(r"(?m)^\s*listen 8080 ssl;", https), https
    assert re.search(r"(?m)^\s*listen 8080;", http), http
    assert "listen 8080 ssl" not in http
    # 探针必须同时覆盖两种入口协议，否则换模板就又回到一直失败。
    _, line = _healthcheck_test()
    assert "https://127.0.0.1:8080/readyz" in line
    assert "http://127.0.0.1:8080/readyz" in line
