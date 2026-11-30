# Stage 27-4 邀请清理失败审计区分失败原因（26-3 残留）：
# 失败审计的 error_code 不再一律 SWEEP_FAILED，按失败类型归类
# （classify_sweep_failure）：Problem 沿用业务码、数据库不可用
# SWEEP_DB_UNAVAILABLE、删除单行约束失败 SWEEP_DELETE_FAILED、
# 其余数据库层错误 SWEEP_DB_ERROR、其他异常 SWEEP_FAILED 兜底；
# CLI 的失败审计与 stderr 输出同步带上原因码，手动触发接口失败时
# 通用失败审计同样只记一条、error_code 即原因码。
import json

import pytest
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError, SQLAlchemyError

from model_platform.cli import sweep_expired_invites_command
from model_platform.errors import Problem
from model_platform.models import AuditEvent
from model_platform.services.workspace_invites import classify_sweep_failure


def _db_error(cls, message):
    return cls("SELECT 1", None, Exception(message))


def _sweep_failure_events(app):
    with app.state.sessions() as db:
        return db.scalars(select(AuditEvent).where(
            AuditEvent.action == "invitations.sweep_failed")).all()


@pytest.mark.parametrize("exc,code", [
    (Problem(422, "VALIDATION_ERROR", "宽限期不能为负数"), "VALIDATION_ERROR"),
    (Problem(500, "INTERNAL_ERROR", "清理失败"), "INTERNAL_ERROR"),
    (_db_error(OperationalError, "connection refused"), "SWEEP_DB_CONN_REFUSED"),
    (_db_error(IntegrityError, "FOREIGN KEY constraint failed"), "SWEEP_DELETE_FAILED"),
    (_db_error(DBAPIError, "dbapi boom"), "SWEEP_DB_ERROR"),
    (SQLAlchemyError("sqlalchemy boom"), "SWEEP_DB_ERROR"),
    (RuntimeError("清理失败（测试注入）"), "SWEEP_FAILED"),
])
def test_classify_sweep_failure(exc, code):
    assert classify_sweep_failure(exc) == code


def test_cli_sweep_conn_refused_records_reason_code(app, settings, monkeypatch, capsys):
    import model_platform.cli as cli_module

    def _boom(*args, **kwargs):
        raise OperationalError("SELECT 1", None, Exception("connection refused"))

    monkeypatch.setattr(cli_module, "sweep_expired_invites", _boom)
    with pytest.raises(SystemExit) as excinfo:
        sweep_expired_invites_command(settings, grace_days=0)
    assert excinfo.value.code == 1
    captured = capsys.readouterr()
    # 28-5："connection refused" 不再笼统记 SWEEP_DB_UNAVAILABLE，细化为连接被拒。
    assert json.loads(captured.err)["error"] == "SWEEP_DB_CONN_REFUSED"
    events = _sweep_failure_events(app)
    assert len(events) == 1
    assert events[0].error_code == "SWEEP_DB_CONN_REFUSED"
    assert events[0].result == "failure" and events[0].target_id == "sweep"


def test_cli_sweep_delete_failure_records_reason_code(app, settings, monkeypatch, capsys):
    import model_platform.cli as cli_module

    def _boom(*args, **kwargs):
        raise IntegrityError("DELETE FROM invitations", None,
                             Exception("FOREIGN KEY constraint failed"))

    monkeypatch.setattr(cli_module, "sweep_expired_invites", _boom)
    with pytest.raises(SystemExit) as excinfo:
        sweep_expired_invites_command(settings, grace_days=0)
    assert excinfo.value.code == 1
    captured = capsys.readouterr()
    assert json.loads(captured.err)["error"] == "SWEEP_DELETE_FAILED"
    events = _sweep_failure_events(app)
    assert len(events) == 1
    assert events[0].error_code == "SWEEP_DELETE_FAILED"


def test_api_sweep_conn_refused_records_reason_code(app, admin, monkeypatch):
    from model_platform.api import accounts as accounts_module

    def _boom(*args, **kwargs):
        raise OperationalError("SELECT 1", None, Exception("connection refused"))

    monkeypatch.setattr(accounts_module, "sweep_expired_invites", _boom)
    result = admin.post("/api/v1/admin/invitations/sweep")
    assert result.status_code == 500, result.text
    # 28-5："connection refused" 不再笼统记 SWEEP_DB_UNAVAILABLE，细化为连接被拒。
    assert result.json()["error"]["code"] == "SWEEP_DB_CONN_REFUSED"
    events = _sweep_failure_events(app)
    assert len(events) == 1
    assert events[0].error_code == "SWEEP_DB_CONN_REFUSED"
    assert events[0].result == "failure"


def test_api_sweep_delete_failure_records_reason_code(app, admin, monkeypatch):
    from model_platform.api import accounts as accounts_module

    def _boom(*args, **kwargs):
        raise IntegrityError("DELETE FROM invitations", None,
                             Exception("FOREIGN KEY constraint failed"))

    monkeypatch.setattr(accounts_module, "sweep_expired_invites", _boom)
    result = admin.post("/api/v1/admin/invitations/sweep")
    assert result.status_code == 500, result.text
    assert result.json()["error"]["code"] == "SWEEP_DELETE_FAILED"
    events = _sweep_failure_events(app)
    assert len(events) == 1
    assert events[0].error_code == "SWEEP_DELETE_FAILED"
