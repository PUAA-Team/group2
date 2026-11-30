# Stage 28-5 邀请清理失败原因码细化（27-4 残留）：
# 同为 OperationalError 的连接被拒与连接超时不再同码，按底层错误码
# （psycopg3 的 sqlstate / psycopg2 的 pgcode）与消息关键字再区分；
# 删除阶段（sweep_stage="delete"）约束冲突以外的异常也按阶段归为
# SWEEP_DELETE_FAILED，不再落到通用 SWEEP_FAILED/SWEEP_DB_ERROR。
import json
from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session

from conftest import create_group
from model_platform.administration_models import Invitation
from model_platform.cli import sweep_expired_invites_command
from model_platform.database import utcnow
from model_platform.errors import Problem
from model_platform.models import AuditEvent
from model_platform.services.workspace_invites import classify_sweep_failure


class _PgError(Exception):
    """模拟 psycopg 底层异常：带 sqlstate（psycopg3）或 pgcode（psycopg2）。"""

    def __init__(self, message, sqlstate=None, pgcode=None):
        super().__init__(message)
        self.sqlstate = sqlstate
        self.pgcode = pgcode


def _db_error(cls, message, orig=None):
    return cls("SELECT 1", None, orig if orig is not None else Exception(message))


def _with_stage(exc, stage="delete"):
    exc.sweep_stage = stage
    return exc


@pytest.mark.parametrize("exc,code", [
    # 连接被拒：消息关键字（libpq/psycopg 的拒绝消息含 Connection refused）。
    (_db_error(OperationalError, "connection refused"), "SWEEP_DB_CONN_REFUSED"),
    (_db_error(OperationalError, "could not connect to server: Connection refused"),
     "SWEEP_DB_CONN_REFUSED"),
    (_db_error(OperationalError, "no route to host"), "SWEEP_DB_CONN_REFUSED"),
    # 连接超时：消息关键字（34-5：连接超时与语句超时分记，旧 SWEEP_DB_TIMEOUT 已拆分）。
    (_db_error(OperationalError, "connection to server failed: timeout expired"),
     "SWEEP_DB_CONN_TIMEOUT"),
    (_db_error(OperationalError, "canceling statement due to statement timeout"),
     "SWEEP_DB_STMT_TIMEOUT"),
    # 仅凭错误码区分：消息无关键字时，SQLSTATE 57014（查询取消/语句超时）仍判语句超时。
    (OperationalError("SELECT 1", None, _PgError("ERROR", sqlstate="57014")),
     "SWEEP_DB_STMT_TIMEOUT"),
    # pgcode 路径不破坏关键字判定：08001 + 拒绝消息仍为连接被拒。
    (OperationalError("SELECT 1", None, _PgError("connection refused", pgcode="08001")),
     "SWEEP_DB_CONN_REFUSED"),
    # 鉴权失败不含被拒关键字，不误判为连接被拒，仍为笼统的数据库不可用。
    (_db_error(OperationalError, "FATAL: password authentication failed"),
     "SWEEP_DB_UNAVAILABLE"),
    (_db_error(OperationalError, "database is down"), "SWEEP_DB_UNAVAILABLE"),
    # 删除阶段异常按阶段归类：非数据库异常与一般数据库异常都不再落通用码。
    (_with_stage(RuntimeError("删除失败（测试注入）")), "SWEEP_DELETE_FAILED"),
    (_with_stage(_db_error(DBAPIError, "dbapi boom")), "SWEEP_DELETE_FAILED"),
    # 删除阶段的连接错误仍优先按数据库原因码归类（连接信息比阶段更有诊断价值）。
    (_with_stage(_db_error(OperationalError, "connection refused")),
     "SWEEP_DB_CONN_REFUSED"),
    # 无阶段标记的非数据库异常仍走兜底；Problem 与约束冲突口径不变。
    (RuntimeError("清理失败（测试注入）"), "SWEEP_FAILED"),
    (Problem(422, "VALIDATION_ERROR", "宽限期不能为负数"), "VALIDATION_ERROR"),
    (_db_error(IntegrityError, "FOREIGN KEY constraint failed"), "SWEEP_DELETE_FAILED"),
    (_db_error(DBAPIError, "dbapi boom"), "SWEEP_DB_ERROR"),
    (SQLAlchemyError("sqlalchemy boom"), "SWEEP_DB_ERROR"),
])
def test_classify_sweep_failure_detail(exc, code):
    assert classify_sweep_failure(exc) == code


def _sweep_failure_events(app):
    with app.state.sessions() as db:
        return db.scalars(select(AuditEvent).where(
            AuditEvent.action == "invitations.sweep_failed")).all()


def _seed_expired_registration_invite(app, admin, workspace):
    group = create_group(admin, name="清理失败细分种子组")
    result = admin.post("/api/v1/admin/invitations", json={
        "workspace_id": workspace, "group_id": group["id"], "role": "viewer", "days": 3,
    })
    assert result.status_code == 201, result.text
    invite_id = result.json()["data"]["id"]
    with app.state.sessions() as db:
        item = db.get(Invitation, invite_id)
        item.expires_at = utcnow() - timedelta(days=1)
        db.commit()
    return invite_id


def _boom_delete(self, *args, **kwargs):
    raise RuntimeError("删除失败（测试注入）")


def test_api_sweep_delete_stage_runtime_error(app, admin, workspace, monkeypatch):
    invite_id = _seed_expired_registration_invite(app, admin, workspace)
    monkeypatch.setattr(Session, "delete", _boom_delete)
    result = admin.post("/api/v1/admin/invitations/sweep", params={"grace_days": 0})
    assert result.status_code == 500, result.text
    assert result.json()["error"]["code"] == "SWEEP_DELETE_FAILED"
    events = _sweep_failure_events(app)
    assert len(events) == 1
    assert events[0].error_code == "SWEEP_DELETE_FAILED"
    assert events[0].result == "failure"
    # 清理失败，未删掉的邀请仍在。
    with app.state.sessions() as db:
        assert db.get(Invitation, invite_id) is not None


def test_cli_sweep_delete_stage_runtime_error(app, admin, workspace, settings,
                                              monkeypatch, capsys):
    _seed_expired_registration_invite(app, admin, workspace)
    monkeypatch.setattr(Session, "delete", _boom_delete)
    with pytest.raises(SystemExit) as excinfo:
        sweep_expired_invites_command(settings, grace_days=0)
    assert excinfo.value.code == 1
    captured = capsys.readouterr()
    assert json.loads(captured.err)["error"] == "SWEEP_DELETE_FAILED"
    events = _sweep_failure_events(app)
    assert len(events) == 1
    assert events[0].error_code == "SWEEP_DELETE_FAILED"
