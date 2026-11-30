#!/bin/sh
# Stage 38-5 邀请清理告警 OnFailure 兜底（37-4 残留）：
# systemd 的 OnFailure 单元在邀请清理服务失败时运行本脚本，兜底 37-4 覆盖不到
# 的情形：api 容器未运行时 docker compose exec 本身失败、CLI 根本没跑到，
# 既没记失败审计、也没走 CLI 内的 WxPusher 告警。脚本只读环境变量里的凭据
# （由部署方配在主机 .env，服务文件经 EnvironmentFile 读入），不写真实值、
# 不另写审计；未配 appToken/UID 时静默退出；任何失败都只记日志，退出码恒为 0，
# 绝不影响原服务的退出码（OnFailure 单元本身也不影响原单元的退出码）。
# MT_SWEEP_ALERT_WXPUSHER_API_URL 仅供测试覆盖 curl 失败分支，生产用默认值。
set -u
APP_TOKEN="${MT_SWEEP_ALERT_WXPUSHER_APP_TOKEN:-}"
USER_ID="${MT_SWEEP_ALERT_WXPUSHER_UID:-}"
API_URL="${MT_SWEEP_ALERT_WXPUSHER_API_URL:-https://wxpusher.zjiecode.com/api/send/message}"
if [ -z "$APP_TOKEN" ] || [ -z "$USER_ID" ]; then
    exit 0
fi
if ! command -v curl >/dev/null 2>&1; then
    echo "sweep-failure-alert: curl 不可用，无法发送告警" >&2
    exit 0
fi
_json_escape() {
    # 只转义 JSON 字符串里必须转义的反斜杠与双引号（凭据为不透明字符串）。
    printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g'
}
PAYLOAD=$(printf '{"appToken":"%s","content":"%s","summary":"%s","contentType":1,"uids":["%s"],"topicIds":[],"verifyPayType":0}' \
    "$(_json_escape "$APP_TOKEN")" \
    "邀请清理定时任务失败（systemd OnFailure 兜底）\n清理服务异常退出，CLI 可能未执行（api 容器未运行时 docker compose exec 本身失败），失败审计可能未记，请检查 systemd 与容器状态。" \
    "邀请清理失败（systemd OnFailure 兜底）" \
    "$(_json_escape "$USER_ID")")
RESPONSE_FILE=$(mktemp) || exit 0
trap 'rm -f "$RESPONSE_FILE"' EXIT
HTTP_CODE=$(curl -fsS --max-time 10 -H 'Content-Type: application/json' -d "$PAYLOAD" -o "$RESPONSE_FILE" -w '%{http_code}' "$API_URL" 2>/dev/null) || HTTP_CODE="000"
if [ "$HTTP_CODE" != "200" ] || ! grep -q '"code": *1000' "$RESPONSE_FILE" 2>/dev/null; then
    echo "sweep-failure-alert: 告警发送失败 http=$HTTP_CODE" >&2
fi
exit 0
