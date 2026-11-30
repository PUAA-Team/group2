# Stage 37-4 邀请清理定时任务失败告警（25-4/26-3 残留）：
# systemd 定时器清理失败时，CLI 在记失败审计之外再经 WxPusher 告警管理员
# （失败原因码复用 classify_sweep_failure 的口径，告警只读失败记录、不另写
# 审计；未配 appToken/UID 时不告警；告警本身失败不改变清理退出码）。
import json
from dataclasses import replace

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from model_platform.cli import sweep_expired_invites_command
from model_platform.models import AuditEvent
from model_platform.services import sweep_alert as sweep_alert_module
from model_platform.services.sweep_alert import send_sweep_failure_alert


def _configured(settings):
    return replace(settings,
                   sweep_alert_wxpusher_app_token="test-app-token",
                   sweep_alert_wxpusher_uid="test-uid")


def _sweep_failure_events(app):
    with app.state.sessions() as db:
        return db.scalars(select(AuditEvent).where(
            AuditEvent.action == "invitations.sweep_failed")).all()


def test_cli_sweep_failure_sends_alert_with_reason_code(app, settings, monkeypatch, capsys):
    import model_platform.cli as cli_module

    calls = []

    def _boom(*args, **kwargs):
        raise OperationalError("SELECT 1", None, Exception("connection refused"))

    def _record(*args, **kwargs):
        calls.append((args[1], args[2] if len(args) > 2 else kwargs.get("detail", "")))

    monkeypatch.setattr(cli_module, "sweep_expired_invites", _boom)
    monkeypatch.setattr(cli_module, "send_sweep_failure_alert", _record)
    with pytest.raises(SystemExit) as excinfo:
        sweep_expired_invites_command(settings, grace_days=0)
    assert excinfo.value.code == 1
    # 定时器失败触发告警，原因码与审计/stderr 同一口径。
    assert len(calls) == 1
    assert calls[0][0] == "SWEEP_DB_CONN_REFUSED"
    assert json.loads(capsys.readouterr().err)["error"] == "SWEEP_DB_CONN_REFUSED"
    events = _sweep_failure_events(app)
    assert len(events) == 1
    assert events[0].error_code == "SWEEP_DB_CONN_REFUSED"


def test_alert_payload_contains_reason_code(settings, monkeypatch):
    posted = []

    def _fake_post(payload):
        posted.append(payload)
        return True

    monkeypatch.setattr(sweep_alert_module, "_wxpusher_post", _fake_post)
    assert send_sweep_failure_alert(_configured(settings), "SWEEP_DB_CONN_REFUSED",
                                    "connection refused") is True
    assert len(posted) == 1
    payload = posted[0]
    assert payload["appToken"] == "test-app-token"
    assert payload["uids"] == ["test-uid"]
    # 告警正文与摘要都带原因码，管理员一眼能定位失败类型。
    assert "SWEEP_DB_CONN_REFUSED" in payload["content"]
    assert "SWEEP_DB_CONN_REFUSED" in payload["summary"]
    assert "connection refused" in payload["content"]
    assert "invitations.sweep_failed" in payload["content"]


def test_alert_disabled_without_config(settings, monkeypatch):
    posted = []

    def _fake_post(payload):
        posted.append(payload)
        return True

    monkeypatch.setattr(sweep_alert_module, "_wxpusher_post", _fake_post)
    # appToken 与 UID 缺一即不告警（部署方未配时只记失败审计与日志）。
    assert send_sweep_failure_alert(settings, "SWEEP_FAILED", "boom") is False
    assert send_sweep_failure_alert(
        replace(settings, sweep_alert_wxpusher_app_token="only-token"),
        "SWEEP_FAILED", "boom") is False
    assert posted == []


def test_wxpusher_post_success_criteria(monkeypatch):
    class _FakeResponse:
        def __init__(self, status_code, body):
            self.status_code = status_code
            self._body = body

        def json(self):
            return self._body

    class _FakeClient:
        response = _FakeResponse(200, {"code": 1000})

        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, json=None):
            if isinstance(self.response, Exception):
                raise self.response
            return self.response

    monkeypatch.setattr(httpx, "Client", _FakeClient)
    # WxPusher 成功码 1000 才算告警发出。
    assert sweep_alert_module._wxpusher_post({"content": "x"}) is True
    _FakeClient.response = _FakeResponse(200, {"code": 1001})
    assert sweep_alert_module._wxpusher_post({"content": "x"}) is False
    _FakeClient.response = _FakeResponse(500, {"code": 1000})
    assert sweep_alert_module._wxpusher_post({"content": "x"}) is False
    _FakeClient.response = httpx.ConnectError("connect failed", request=None)
    assert sweep_alert_module._wxpusher_post({"content": "x"}) is False


def test_alert_failure_does_not_change_exit_code(app, settings, monkeypatch, capsys):
    import model_platform.cli as cli_module

    def _boom(*args, **kwargs):
        raise OperationalError("SELECT 1", None, Exception("connection refused"))

    def _alert_boom(*args, **kwargs):
        raise RuntimeError("告警通道炸了（测试注入）")

    monkeypatch.setattr(cli_module, "sweep_expired_invites", _boom)
    monkeypatch.setattr(cli_module, "send_sweep_failure_alert", _alert_boom)
    with pytest.raises(SystemExit) as excinfo:
        sweep_expired_invites_command(_configured(settings), grace_days=0)
    # 告警失败不影响清理退出码与失败审计。
    assert excinfo.value.code == 1
    assert json.loads(capsys.readouterr().err)["error"] == "SWEEP_DB_CONN_REFUSED"
    events = _sweep_failure_events(app)
    assert len(events) == 1
    assert events[0].error_code == "SWEEP_DB_CONN_REFUSED"
