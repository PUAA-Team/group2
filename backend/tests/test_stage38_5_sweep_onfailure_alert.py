"""Stage 38-5：邀请清理告警 OnFailure 兜底（37-4 残留）。

37-4 的告警只在 CLI 跑到且清理失败时触发；api 容器未运行时
`docker compose exec` 本身失败、CLI 根本没跑到，既没记失败审计、也没走
CLI 内的 WxPusher 告警。本阶段给清理服务加 systemd OnFailure 单元，失败
时在主机侧经 curl 调 WxPusher 告警兜底该情形。
"""
import configparser
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "deploy" / "server"

SWEEP_SERVICE = DEPLOY / "model-platform-invite-sweep.service"
FAILURE_SERVICE = DEPLOY / "model-platform-invite-sweep-failure.service"
FAILURE_TIMER = DEPLOY / "model-platform-invite-sweep.timer"
ALERT_SCRIPT = DEPLOY / "sweep-failure-alert.sh"


def _read_unit(path):
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(path, encoding="utf-8")
    return parser


def test_onfailure_unit_wiring():
    sweep = _read_unit(SWEEP_SERVICE)
    assert sweep["Unit"]["onfailure"] == "model-platform-invite-sweep-failure.service", (
        "清理服务失败时应拉起 OnFailure 兜底单元")
    assert _read_unit(FAILURE_TIMER)["Timer"]["unit"] == "model-platform-invite-sweep.service", (
        "定时器仍应指向清理服务本身，不直接指向兜底单元")
    failure = _read_unit(FAILURE_SERVICE)
    assert failure["Service"]["type"] == "oneshot"
    # 凭据由部署方配在主机 .env，服务文件只读变量、不写真实值。
    assert failure["Service"]["environmentfile"] == (
        "/srv/model-platform/current/deploy/server/.env")
    assert failure["Service"]["execstart"] == (
        "/bin/sh /srv/model-platform/current/deploy/server/sweep-failure-alert.sh")
    # 兜底单元不依赖容器：api 未运行时正是它要覆盖的情形。
    assert "docker.service" not in failure["Unit"].get("requires", ""), (
        "兜底单元不应 Requires docker.service，否则 api 未运行时它也不会被拉起")


def test_alert_script_env_only_and_never_fails():
    text = ALERT_SCRIPT.read_text(encoding="utf-8")
    # 凭据只读环境变量：脚本里两个凭据变量各只出现一次（即 ${VAR:-} 展开处），
    # 不写真实值、不从别处读凭据。
    assert text.count("MT_SWEEP_ALERT_WXPUSHER_APP_TOKEN") == 1
    assert text.count("MT_SWEEP_ALERT_WXPUSHER_UID") == 1
    assert 'APP_TOKEN="${MT_SWEEP_ALERT_WXPUSHER_APP_TOKEN:-}"' in text
    assert 'USER_ID="${MT_SWEEP_ALERT_WXPUSHER_UID:-}"' in text
    # 退出码恒为 0：脚本里不应出现任何非零退出。
    assert re.search(r"(?m)^\s*exit\s+[1-9]", text) is None, "告警脚本不应以非零码退出"
    assert text.rstrip().endswith("exit 0")
    # 语法检查。
    assert subprocess.run(["/bin/sh", "-n", str(ALERT_SCRIPT)],
                          capture_output=True, timeout=30).returncode == 0
    # 未配凭据时静默退出，不发请求、不报错。
    assert subprocess.run(["/bin/sh", str(ALERT_SCRIPT)], env={},
                          capture_output=True, timeout=30).returncode == 0
    # 配了凭据但告警通道不可达（本地拒连端口）时同样退出 0，不影响原服务退出码。
    env = {"PATH": "/usr/bin:/bin",
           "MT_SWEEP_ALERT_WXPUSHER_APP_TOKEN": "test-token",
           "MT_SWEEP_ALERT_WXPUSHER_UID": "test-uid",
           "MT_SWEEP_ALERT_WXPUSHER_API_URL": "http://127.0.0.1:9/"}
    result = subprocess.run(["/bin/sh", str(ALERT_SCRIPT)], env=env,
                            capture_output=True, timeout=30)
    assert result.returncode == 0
    assert b"sweep-failure-alert" in result.stderr, "通道失败时应记一条日志"
