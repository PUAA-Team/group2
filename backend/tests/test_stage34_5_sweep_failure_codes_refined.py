# Stage 34-5 邀请清理失败原因码再细化（28-5 残留）：
# 28-5 只区分到消息关键字与 SQLSTATE 一级，DNS 解析失败与端口不可达仍同记
# SWEEP_DB_CONN_REFUSED，连接超时与语句超时仍同记 SWEEP_DB_TIMEOUT。
# 本轮按底层错误消息再分一层：DNS 解析失败记 SWEEP_DB_DNS_FAILED、
# 连接超时与语句超时分记 SWEEP_DB_CONN_TIMEOUT / SWEEP_DB_STMT_TIMEOUT；
# 旧 SWEEP_DB_TIMEOUT 随之拆分，不再产生。失败审计 error_code、CLI stderr
# 输出与接口响应都走同一 classify_sweep_failure，新码自动同步带上。
import pytest
from datetime import timedelta
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from conftest import create_group
from model_platform.administration_models import Invitation
from model_platform.database import utcnow
from model_platform.models import AuditEvent
from model_platform.services.workspace_invites import classify_sweep_failure


class _PgError(Exception):
    """模拟 psycopg 底层异常：带 sqlstate（psycopg3）或 pgcode（psycopg2）。"""

    def __init__(self, message, sqlstate=None, pgcode=None):
        super().__init__(message)
        self.sqlstate = sqlstate
        self.pgcode = pgcode


def _db_error(message, orig=None):
    return OperationalError("SELECT 1", None, orig if orig is not None else Exception(message))


@pytest.mark.parametrize("exc,code", [
    # DNS 解析失败：单独立码，不再与端口不可达同记连接被拒。
    (_db_error("could not translate host name \"db.example.com\" to address: "
               "Name or service not known"), "SWEEP_DB_DNS_FAILED"),
    (_db_error("temporary failure in name resolution"), "SWEEP_DB_DNS_FAILED"),
    (_db_error("nodename nor servname provided, or not known"), "SWEEP_DB_DNS_FAILED"),
    (_db_error("could not translate host name \"db\" to address: no such host"),
     "SWEEP_DB_DNS_FAILED"),
    # 优先级：消息同时含 DNS 与连接被拒关键字时，DNS 先命中。
    (_db_error("could not connect to server: temporary failure in name resolution"),
     "SWEEP_DB_DNS_FAILED"),
    # 连接超时：libpq 连接超时消息与连接池取连接超时。
    (_db_error("connection to server at \"10.0.0.5\", port 5432 failed: Connection timed out"),
     "SWEEP_DB_CONN_TIMEOUT"),
    (_db_error("QueuePool limit of size 5 overflow 10 reached, connection timed out, "
               "timeout=30.00"), "SWEEP_DB_CONN_TIMEOUT"),
    # 优先级：同时含“连不上”与“超时”时，超时先命中（是连接超时，不是被拒）。
    (_db_error("could not connect to server: Connection timed out"),
     "SWEEP_DB_CONN_TIMEOUT"),
    # 未命中语句口径的超时按连接侧计（PostgreSQL 语句超时必带 canceling
    # statement/57014，见下两组）。
    (_db_error("operation timed out"), "SWEEP_DB_CONN_TIMEOUT"),
    # 语句超时：锁超时同样是语句被取消，走同一码。
    (_db_error("canceling statement due to lock timeout"), "SWEEP_DB_STMT_TIMEOUT"),
    # 优先级：错误码先于消息——57014 即使配连接被拒消息仍判语句超时。
    (OperationalError("SELECT 1", None,
                      _PgError("connection refused", sqlstate="57014")),
     "SWEEP_DB_STMT_TIMEOUT"),
    # pgcode 路径：57014 配语句超时消息仍判语句超时。
    (OperationalError("SELECT 1", None,
                      _PgError("canceling statement due to statement timeout", pgcode="57014")),
     "SWEEP_DB_STMT_TIMEOUT"),
    # 旧码行为不变：端口不可达仍记连接被拒，鉴权失败仍记数据库不可用。
    (_db_error("connection refused"), "SWEEP_DB_CONN_REFUSED"),
    (_db_error("could not connect to server: Connection refused"),
     "SWEEP_DB_CONN_REFUSED"),
    (_db_error("FATAL: password authentication failed"), "SWEEP_DB_UNAVAILABLE"),
])
def test_classify_sweep_failure_refined(exc, code):
    assert classify_sweep_failure(exc) == code


def test_no_timeout_case_produces_old_code():
    """旧 SWEEP_DB_TIMEOUT 已拆分：任一超时消息只产生连接/语句超时二码之一。"""
    messages = ["connection to server failed: timeout expired",
                "canceling statement due to statement timeout",
                "operation timed out", "Connection timed out"]
    for message in messages:
        assert classify_sweep_failure(_db_error(message)) in {
            "SWEEP_DB_CONN_TIMEOUT", "SWEEP_DB_STMT_TIMEOUT"}


def _sweep_failure_events(app):
    with app.state.sessions() as db:
        return db.scalars(select(AuditEvent).where(
            AuditEvent.action == "invitations.sweep_failed")).all()


def test_api_sweep_dns_failure_code(app, admin, workspace, monkeypatch):
    """接口响应与失败审计同步带上新码：删除阶段抛 DNS 解析失败的
    OperationalError，接口返回 500 SWEEP_DB_DNS_FAILED，审计只记一条。"""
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

    def _boom_delete(self, *args, **kwargs):
        raise _db_error("could not translate host name \"db.example.com\" to address: "
                        "Name or service not known")

    monkeypatch.setattr(Session, "delete", _boom_delete)
    result = admin.post("/api/v1/admin/invitations/sweep", params={"grace_days": 0})
    assert result.status_code == 500, result.text
    assert result.json()["error"]["code"] == "SWEEP_DB_DNS_FAILED"
    events = _sweep_failure_events(app)
    assert len(events) == 1
    assert events[0].error_code == "SWEEP_DB_DNS_FAILED"
    assert events[0].result == "failure"
    with app.state.sessions() as db:
        assert db.get(Invitation, invite_id) is not None
