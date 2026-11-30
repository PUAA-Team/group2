# Stage 37-4 邀请清理定时任务失败告警（25-4/26-3 残留）：
# systemd 定时器每天 04:00 调 CLI 清理过期邀请，清理失败时 CLI 已记一条
# invitations.sweep_failed 失败审计并以非零码退出；本模块把这次失败再经
# WxPusher 推送给管理员（失败原因码复用 classify_sweep_failure 的口径）。
# 告警只读失败记录、不另写审计；未配 appToken/UID 时不告警；告警本身失败
# 只记日志，绝不改变清理的退出码（调用方另有兜底 try/except）。
import logging

import httpx

from ..config import Settings

logger = logging.getLogger("model_platform")

WXPUSHER_API_URL = "https://wxpusher.zjiecode.com/api/send/message"
WXPUSHER_TIMEOUT_SECONDS = 10
# WxPusher 成功码：1000 表示任务已创建（不是送达确认，状态查询接口已废弃，不轮询）。
WXPUSHER_SUCCESS_CODE = 1000


def _wxpusher_post(payload):
    """向 WxPusher 发一条消息；成功返回 True，其余一律 False（不抛异常）。"""
    try:
        with httpx.Client(timeout=WXPUSHER_TIMEOUT_SECONDS, trust_env=False) as client:
            response = client.post(WXPUSHER_API_URL, json=payload)
        if response.status_code != 200:
            logger.warning("sweep_alert_wxpusher_http status=%s", response.status_code)
            return False
        if response.json().get("code") != WXPUSHER_SUCCESS_CODE:
            logger.warning("sweep_alert_wxpusher_code code=%s",
                           response.json().get("code"))
            return False
        return True
    except Exception as exc:  # 告警通道本身不可用时只记日志，不影响清理退出码。
        logger.warning("sweep_alert_wxpusher_failed type=%s", type(exc).__name__)
        return False


def send_sweep_failure_alert(settings, error_code, detail=""):
    """清理失败时经 WxPusher 告警；未配置或发送失败返回 False，永不抛异常。

    settings: Settings（含 MT_SWEEP_ALERT_WXPUSHER_APP_TOKEN/UID）；
    error_code: classify_sweep_failure 归类的原因码（如 SWEEP_DB_CONN_REFUSED）；
    detail: 失败详情摘要（CLI 传入截断后的异常消息）。
    """
    if not settings.sweep_alert_wxpusher_app_token or not settings.sweep_alert_wxpusher_uid:
        logger.debug("sweep_alert_disabled")
        return False
    detail = (detail or "")[:200]
    content = ("邀请清理定时任务失败\n"
               f"原因码：{error_code}\n"
               f"详情：{detail or '—'}\n"
               "失败审计已记 invitations.sweep_failed，请检查数据库与定时任务状态。")
    payload = {
        "appToken": settings.sweep_alert_wxpusher_app_token,
        "content": content,
        "summary": f"邀请清理失败：{error_code}",
        "contentType": 1,
        "uids": [settings.sweep_alert_wxpusher_uid],
        "topicIds": [],
        "verifyPayType": 0,
    }
    return _wxpusher_post(payload)
