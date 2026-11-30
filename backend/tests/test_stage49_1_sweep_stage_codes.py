# Stage 49-1 邀请清理查询/审计/提交阶段异常也打阶段标记（28-5 残留）：
# 28-5 只给删除阶段异常打 sweep_stage="delete" 标记，查询过期邀请的两条 SELECT
# 与审计写入/提交阶段异常未打标记，非数据库类异常仍落到通用 SWEEP_FAILED。
# 本轮给查询阶段打 sweep_stage="query"、审计写入与提交阶段打 sweep_stage="audit"，
# classify_sweep_failure 按阶段归类：查询阶段非数据库类异常记 SWEEP_QUERY_FAILED、
# 审计/提交阶段非数据库类异常记 SWEEP_AUDIT_FAILED；数据库类异常仍优先按原因码
# 归类（OperationalError 按 28-5/34-5 口径、IntegrityError 仍 SWEEP_DELETE_FAILED，
# 与删除阶段同一优先级）；Problem 原样透传、不打标记。
import pytest
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError, SQLAlchemyError

from conftest import create_group
from model_platform.administration_models import Invitation
from model_platform.database import utcnow
from model_platform.errors import Problem
from model_platform.models import AuditEvent
from model_platform.services.workspace_invites import classify_sweep_failure


def _db_error(cls, message, orig=None):
    return cls("SELECT 1", None, orig if orig is not None else Exception(message))


def _with_stage(exc, stage):
    exc.sweep_stage = stage
    return exc


@pytest.mark.parametrize("exc,code", [
    # 查询阶段非数据库异常记 SWEEP_QUERY_FAILED，不再落通用码。
    (_with_stage(RuntimeError("查询失败（测试注入）"), "query"), "SWEEP_QUERY_FAILED"),
    (_with_stage(_db_error(DBAPIError, "dbapi boom"), "query"), "SWEEP_QUERY_FAILED"),
    # 审计/提交阶段非数据库异常记 SWEEP_AUDIT_FAILED，不再落通用码。
    (_with_stage(RuntimeError("审计失败（测试注入）"), "audit"), "SWEEP_AUDIT_FAILED"),
    (_with_stage(_db_error(DBAPIError, "dbapi boom"), "audit"), "SWEEP_AUDIT_FAILED"),
    # 数据库类异常仍优先按原因码归类，与删除阶段同一优先级：查询阶段的连接
    # 错误仍按数据库原因码归类（连接信息比阶段更有诊断价值）。
    (_with_stage(_db_error(OperationalError, "connection refused"), "query"),
     "SWEEP_DB_CONN_REFUSED"),
    (_with_stage(_db_error(OperationalError, "connection refused"), "audit"),
     "SWEEP_DB_CONN_REFUSED"),
    # 约束冲突仍记 SWEEP_DELETE_FAILED，不随阶段改码。
    (_with_stage(_db_error(IntegrityError, "FOREIGN KEY constraint failed"), "query"),
     "SWEEP_DELETE_FAILED"),
    (_with_stage(_db_error(IntegrityError, "FOREIGN KEY constraint failed"), "audit"),
     "SWEEP_DELETE_FAILED"),
    # Problem 原样透传业务码，不打标记。
    (_with_stage(Problem(422, "VALIDATION_ERROR", "宽限期不能为负数"), "query"),
     "VALIDATION_ERROR"),
    # 无阶段标记的非数据库异常仍走兜底；删除阶段口径不变。
    (RuntimeError("清理失败（测试注入）"), "SWEEP_FAILED"),
    (_with_stage(RuntimeError("删除失败（测试注入）"), "delete"), "SWEEP_DELETE_FAILED"),
    (_db_error(DBAPIError, "dbapi boom"), "SWEEP_DB_ERROR"),
    (SQLAlchemyError("sqlalchemy boom"), "SWEEP_DB_ERROR"),
])
def test_classify_sweep_failure_stage_codes(exc, code):
    assert classify_sweep_failure(exc) == code


def _sweep_failure_events(app):
    with app.state.sessions() as db:
        return db.scalars(select(AuditEvent).where(
            AuditEvent.action == "invitations.sweep_failed")).all()


def _seed_expired_registration_invite(app, admin, workspace):
    group = create_group(admin, name="清理失败分段种子组")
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


def _boom_select(*args, **kwargs):
    raise RuntimeError("查询失败（测试注入）")


def test_api_sweep_query_stage_runtime_error(app, admin, workspace, monkeypatch):
    """查询阶段抛 RuntimeError：接口返回 500 SWEEP_QUERY_FAILED，失败审计只记一条，
    未删掉的邀请仍在。"""
    invite_id = _seed_expired_registration_invite(app, admin, workspace)
    monkeypatch.setattr("model_platform.services.workspace_invites.select", _boom_select)
    result = admin.post("/api/v1/admin/invitations/sweep", params={"grace_days": 0})
    assert result.status_code == 500, result.text
    assert result.json()["error"]["code"] == "SWEEP_QUERY_FAILED"
    events = _sweep_failure_events(app)
    assert len(events) == 1
    assert events[0].error_code == "SWEEP_QUERY_FAILED"
    assert events[0].result == "failure"
    with app.state.sessions() as db:
        assert db.get(Invitation, invite_id) is not None


def _boom_audit(*args, **kwargs):
    raise RuntimeError("审计失败（测试注入）")


def test_api_sweep_audit_stage_runtime_error(app, admin, workspace, monkeypatch):
    """审计写入阶段抛 RuntimeError：接口返回 500 SWEEP_AUDIT_FAILED，失败审计只记一条，
    删除未提交、邀请仍在。"""
    invite_id = _seed_expired_registration_invite(app, admin, workspace)
    monkeypatch.setattr("model_platform.services.workspace_invites.audit", _boom_audit)
    result = admin.post("/api/v1/admin/invitations/sweep", params={"grace_days": 0})
    assert result.status_code == 500, result.text
    assert result.json()["error"]["code"] == "SWEEP_AUDIT_FAILED"
    events = _sweep_failure_events(app)
    assert len(events) == 1
    assert events[0].error_code == "SWEEP_AUDIT_FAILED"
    assert events[0].result == "failure"
    with app.state.sessions() as db:
        assert db.get(Invitation, invite_id) is not None


def _boom_select_operational(*args, **kwargs):
    raise _db_error(OperationalError, "connection refused")


def test_api_sweep_query_stage_operational_error(app, admin, workspace, monkeypatch):
    """查询阶段抛连接被拒的 OperationalError：仍按数据库原因码归类为
    SWEEP_DB_CONN_REFUSED，不记阶段码。"""
    invite_id = _seed_expired_registration_invite(app, admin, workspace)
    monkeypatch.setattr("model_platform.services.workspace_invites.select",
                        _boom_select_operational)
    result = admin.post("/api/v1/admin/invitations/sweep", params={"grace_days": 0})
    assert result.status_code == 500, result.text
    assert result.json()["error"]["code"] == "SWEEP_DB_CONN_REFUSED"
    events = _sweep_failure_events(app)
    assert len(events) == 1
    assert events[0].error_code == "SWEEP_DB_CONN_REFUSED"
    assert events[0].result == "failure"
    with app.state.sessions() as db:
        assert db.get(Invitation, invite_id) is not None
