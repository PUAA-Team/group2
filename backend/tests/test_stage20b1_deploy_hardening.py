"""Stage 20B-1：部署加固回归测试（纯配置/脚本校验，不依赖数据库与 Docker）。

覆盖：compose.yaml 能力收紧与镜像固定、nginx 模板安全头与 TLS_IP 参数化、
.env.example 参数化、certbot 镜像固定、backup.sh 备份正确的库、
restore.sh 校验函数、systemd 备份定时任务、旧 IP 清理。
"""
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "deploy" / "server"
OLD_IP = "47.93.115.188"
MINIMAL_CAPS = {"CHOWN", "DAC_OVERRIDE", "SETGID", "SETUID"}

REQUIRED_HEADERS = [
    'X-Content-Type-Options "nosniff"',
    'X-Frame-Options "DENY"',
    'Referrer-Policy "strict-origin-when-cross-origin"',
    "Content-Security-Policy",
]


def read(path):
    return path.read_text(encoding="utf-8")


def service_block(text, name):
    """按缩进取出 compose.yaml 里某服务的配置块（含 x-control 锚）。"""
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if re.match(rf"^  {name}:", line))
    end = next((i for i in range(start + 1, len(lines))
                if re.match(r"^  \S", lines[i]) or re.match(r"^\S", lines[i])), len(lines))
    return "\n".join(lines[start:end])


def top_block(text, name):
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if re.match(rf"^{name}:", line))
    end = next((i for i in range(start + 1, len(lines))
                if re.match(r"^\S", lines[i])), len(lines))
    return "\n".join(lines[start:end])


def shell_path(path):
    return shlex.quote(path.as_posix())


def run_bash(script, timeout=30):
    # Windows 的系统 bash 可能是 WSL 启动器，优先用 Git for Windows 自带的 Bash。
    bash = "bash"
    if os.name == "nt" and (git := shutil.which("git")):
        git_bash = Path(git).parents[1] / "bin" / "bash.exe"
        if git_bash.is_file():
            bash = str(git_bash)
    return subprocess.run([bash, "-c", script], cwd=DEPLOY, capture_output=True,
                          encoding="utf-8", timeout=timeout)


# ---------- compose.yaml ----------

def test_compose_control_services_drop_capabilities():
    text = read(DEPLOY / "compose.yaml")
    control = top_block(text, "x-control")
    assert "cap_drop: [ALL]" in control
    assert "security_opt: [no-new-privileges:true]" in control
    for name in ("api", "operations", "migrate"):
        assert "<<: *control" in service_block(text, name), name


def test_compose_hf_proxy_is_opt_in_and_only_available_to_importers():
    text = read(DEPLOY / "compose.yaml")
    assert "environment: &control_environment" in top_block(text, "x-control")
    for service in ("api", "operations"):
        block = service_block(text, service)
        assert "<<: *control_environment" in block
        assert "MT_HF_PROXY_URL: ${MT_HF_PROXY_URL:-}" in block
    for service in ("migrate", "db", "gateway"):
        assert "MT_HF_PROXY_URL" not in service_block(text, service)
    assert len(re.findall(r"^\s*MT_HF_PROXY_URL:", text, re.M)) == 2
    assert re.search(r"^MT_HF_PROXY_URL=$", read(DEPLOY / ".env.example"), re.M)


def test_obs_credentials_only_reach_api():
    text = read(DEPLOY / "compose.yaml")
    for name in ("MT_OBS_AK", "MT_OBS_SK", "MT_OBS_BUCKET"):
        assert f"{name}: ${{{name}:-}}" in service_block(text, "api")
        assert text.count(name) == 2
        assert re.search(rf"^{name}=$", read(DEPLOY / ".env.example"), re.M)


def test_compose_db_and_gateway_drop_capabilities_with_minimal_add():
    text = read(DEPLOY / "compose.yaml")
    for name in ("db", "gateway"):
        block = service_block(text, name)
        assert "cap_drop: [ALL]" in block, name
        assert "security_opt: [no-new-privileges:true]" in block, name
        added = set(re.search(r"cap_add: \[([^\]]+)\]", block).group(1).replace(" ", "").split(","))
        assert added <= MINIMAL_CAPS, (name, added)


def test_compose_images_pinned_no_latest():
    text = read(DEPLOY / "compose.yaml")
    images = re.findall(r"^\s*image: (.+)$", text, re.M)
    assert images, "compose 里没有 image 声明"
    for image in images:
        assert ":latest" not in image, image
        assert "stable-alpine" not in image, image
    gateway = service_block(text, "gateway")
    assert "image: nginx:1.30.8-alpine" in gateway
    assert "image: postgres:17-bookworm" in service_block(text, "db")


def test_compose_gateway_healthcheck_and_template_mount():
    text = read(DEPLOY / "compose.yaml")
    gateway = service_block(text, "gateway")
    assert "healthcheck:" in gateway
    assert "wget" in gateway and "/readyz" in gateway
    assert "curl" not in gateway  # alpine 镜像只有 wget，没有 curl
    assert ":/etc/nginx/templates/default.conf.template:ro" in gateway
    assert "TLS_IP: ${TLS_IP:?set TLS IP or hostname}" in gateway


# ---------- nginx 模板 ----------

def check_nginx_template(path, https):
    text = read(path)
    assert OLD_IP not in text
    for header in REQUIRED_HEADERS:
        assert header in text, (path, header)
    if https:
        assert "Strict-Transport-Security" in text
        assert "${TLS_IP}" in text
    else:
        assert "Strict-Transport-Security" not in text
        assert "${TLS_IP}" not in text
    # 大括号平衡、每条指令以分号或块结束。
    depth = 0
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        depth += stripped.count("{") - stripped.count("}")
        assert depth >= 0, (path, line)
        if depth == 0 and not stripped.endswith((";", "{", "}")):
            raise AssertionError((path, line))
    assert depth == 0, path
    # 只允许 nginx 自身变量与 ${TLS_IP}，避免 envsubst 误替换。
    variables = set(re.findall(r"\$(\w+|\{\w+\})", text))
    assert variables <= {"http_host", "remote_addr", "scheme", "{TLS_IP}",
                         "http_upgrade", "connection_upgrade"}, variables
    # WebSocket uses an Nginx-defined map, never an additional envsubst input.
    assert re.search(r"map \$http_upgrade \$connection_upgrade \{\s*default upgrade;\s*'' close;\s*\}", text)
    assert "proxy_http_version 1.1;" in text
    assert "proxy_set_header Upgrade $http_upgrade;" in text
    assert "proxy_set_header Connection $connection_upgrade;" in text


def test_nginx_https_template_headers_and_tls_ip():
    check_nginx_template(DEPLOY / "nginx-https.conf.template", https=True)


def test_nginx_http_template_headers_no_hsts():
    check_nginx_template(DEPLOY / "nginx-http.conf.template", https=False)


def test_nginx_csp_allows_only_same_origin():
    text = read(DEPLOY / "nginx-https.conf.template")
    csp = re.search(r'Content-Security-Policy "([^"]+)"', text).group(1)
    assert "script-src 'self'" in csp
    assert "connect-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "object-src 'none'" in csp
    # 前端 JS 模板仍有少量 style="..." 行内样式，见验收文档残留边界。
    assert "style-src 'self' 'unsafe-inline'" in csp


# ---------- .env.example / 续期 / systemd ----------

def test_env_example_parameterized_no_old_ip():
    text = read(DEPLOY / ".env.example")
    assert OLD_IP not in text
    assert "PUBLIC_HOST=8.152.206.86" in text
    assert "TLS_IP=8.152.206.86" in text
    assert "GATEWAY_CONFIG=./nginx-https.conf.template" in text
    assert "MT_PUBLIC_ORIGIN=https://8.152.206.86:5488" in text


def load_renew_module():
    spec = importlib.util.spec_from_file_location(
        "renew_certificate", DEPLOY / "renew_certificate.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_renew_certificate_image_pinned(monkeypatch):
    module = load_renew_module()
    assert module.CERTBOT_IMAGE == "certbot/certbot:v5.10.0"
    assert ":latest" not in read(DEPLOY / "renew_certificate.py")
    assert OLD_IP not in read(DEPLOY / "renew_certificate.py")
    monkeypatch.setenv("TLS_IP", "8.152.206.86")
    assert module.resolve_tls_ip() == "8.152.206.86"
    assert module.resolve_tls_ip("1.2.3.4") == "1.2.3.4"
    monkeypatch.delenv("TLS_IP")
    monkeypatch.setenv("PUBLIC_HOST", "8.152.206.86")
    assert module.resolve_tls_ip() == "8.152.206.86"


def test_renew_certificate_requires_address(tmp_path):
    module = load_renew_module()
    with pytest.raises(ValueError, match="TLS_IP"):
        module.renew(tmp_path, None)


def test_certificate_service_uses_tls_ip():
    text = read(DEPLOY / "model-platform-certificate.service")
    assert OLD_IP not in text
    assert "EnvironmentFile=-/srv/model-platform/current/deploy/server/.env" in text
    assert "--ip ${TLS_IP}" in text


def test_backup_timer_daily_0300():
    timer = read(DEPLOY / "model-platform-backup.timer")
    assert "OnCalendar=*-*-* 03:00:00" in timer
    assert "Persistent=true" in timer
    assert "Unit=model-platform-backup.service" in timer
    service = read(DEPLOY / "model-platform-backup.service")
    assert "backup.sh /srv/model-platform" in service


# ---------- backup.sh / restore.sh ----------

def test_backup_script_dumps_application_database():
    text = read(DEPLOY / "backup.sh")
    assert 'pg_dump -U "${APP_USER}" -Fc -d "${APP_DATABASE}"' in text
    assert 'APP_DATABASE="model_platform"' in text
    # 旧 bug：容器内 ${POSTGRES_USER:-model_platform} 展开成 postgres，
    # 实际备份的是 postgres 维护库而不是应用库（注释里提及旧写法除外）。
    assert 'pg_dump -U "${POSTGRES_USER' not in text
    assert "sh -c 'pg_dump" not in text
    assert "tables.txt" in text and "backup.json" in text
    result = run_bash("bash -n ./backup.sh")
    assert result.returncode == 0, result.stderr
    result = run_bash("bash ./backup.sh --help")
    assert result.returncode == 0 and "用法" in result.stdout


def test_restore_script_argument_validation():
    result = run_bash("bash -n ./restore.sh")
    assert result.returncode == 0, result.stderr
    result = run_bash("bash ./restore.sh --help")
    assert result.returncode == 0 and "用法" in result.stdout
    result = run_bash("bash ./restore.sh")
    assert result.returncode != 0
    result = run_bash("bash ./restore.sh --backup-dir /definitely/not/here --yes")
    assert result.returncode != 0


def test_restore_verify_counts(tmp_path):
    # 模拟 Linux 备份脚本写出的 LF 清单。
    manifest = tmp_path / "tables.txt"
    manifest.write_text("users 3\njobs 0\n", encoding="utf-8", newline="\n")
    actual = tmp_path / "actual.txt"
    actual.write_text("users 3\njobs 0\n", encoding="utf-8", newline="\n")
    script = (
        "source ./restore.sh; "
        f"if verify_counts {shell_path(manifest)} {shell_path(actual)}; then echo PASS; else echo FAIL; fi"
    )
    assert run_bash(script).stdout.strip() == "PASS"
    actual.write_text("users 2\njobs 0\n", encoding="utf-8", newline="\n")
    assert run_bash(script).stdout.strip() == "FAIL"
    actual.write_text("users 3\n", encoding="utf-8", newline="\n")
    assert run_bash(script).stdout.strip() == "FAIL"
    actual.write_text("users 3\njobs 0\nextra 1\n", encoding="utf-8", newline="\n")
    assert run_bash(script).stdout.strip() == "FAIL"


def test_restore_verify_storage(tmp_path):
    manifest = tmp_path / "backup.json"
    manifest.write_text('{\n  "storage_files": 5\n}\n', encoding="utf-8")
    script = (
        "source ./restore.sh; "
        f"if verify_storage {shell_path(manifest)} 5; then echo PASS; else echo FAIL; fi"
    )
    assert run_bash(script).stdout.strip() == "PASS"
    script = (
        "source ./restore.sh; "
        f"if verify_storage {shell_path(manifest)} 4; then echo PASS; else echo FAIL; fi"
    )
    assert run_bash(script).stdout.strip() == "FAIL"


def test_restore_manifest_sha_extraction(tmp_path):
    # 回归：grep 提取摘要时不能用 [0-9a-f]*，否则 "dump_sha256" 里的
    # 十六进制字母（d/a/f/256）会被当成摘要片段，导致校验恒失败。
    manifest = tmp_path / "backup.json"
    sha = "f03e0d0bdb1db497ad29ed581efd1bdae6b93f61bc0e8ca499721771618ee187"
    manifest.write_text(f'{{\n  "dump_sha256": "{sha}"\n}}\n', encoding="utf-8")
    script = (
        f"grep -oE '\"dump_sha256\": \"[0-9a-f]{{64}}\"' {shell_path(manifest)} "
        f"| grep -oE '[0-9a-f]{{64}}'"
    )
    assert run_bash(script).stdout.strip() == sha


def test_runtime_storage_uses_compose_bind_mount_and_legacy_fallback(tmp_path):
    mount = tmp_path / "custom application dir"
    mount.mkdir()
    legacy = tmp_path / "runtime/storage"
    legacy.mkdir(parents=True)
    config = tmp_path / "compose.json"
    scripts = (
        "set -euo pipefail; source ./runtime-storage.sh; "
        f"export MODEL_PLATFORM_PYTHON={shell_path(Path(sys.executable))}; "
        f"compose() {{ test \"$*\" = 'config --format json' && cat {shell_path(config)}; }}; "
        f"selected=$(resolve_app_runtime {shell_path(tmp_path)}); "
    )
    for volumes, expected in (
        ([{"type": "bind", "source": mount.as_posix(), "target": "/runtime"}], mount),
        ([], legacy.parent),
    ):
        config.write_text(json.dumps({"services": {"api": {"volumes": volumes}}}), encoding="utf-8")
        result = run_bash(scripts + f'test "$selected" -ef {shell_path(expected)}')
        assert result.returncode == 0, result.stderr
    config.write_text(json.dumps({"services": {"api": {"volumes": [
        {"type": "volume", "source": "data", "target": "/runtime"},
    ]}}}), encoding="utf-8")
    assert run_bash(scripts).returncode != 0


def test_no_old_ip_in_live_deploy_files():
    live = ["compose.yaml", "nginx-https.conf.template", "nginx-http.conf.template",
            ".env.example", "renew_certificate.py", "backup.sh", "restore.sh",
            "model-platform-certificate.service", "model-platform-certificate.timer",
            "model-platform-backup.service", "model-platform-backup.timer"]
    offenders = [name for name in live if OLD_IP in read(DEPLOY / name)]
    assert offenders == []
    assert not (DEPLOY / "nginx-https.conf").exists()
    assert not (DEPLOY / "nginx-http.conf").exists()
