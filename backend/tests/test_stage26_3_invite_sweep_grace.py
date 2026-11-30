# Stage 26-3 过期邀请清理保留宽限期与失败告警（25-4 残留）：
# sweep 增加 grace_days 参数（默认 7 天），过期后宽限期内仍保留、宽限期满才删除，
# CLI 与手动触发接口透传；定时任务执行失败时记失败审计并输出错误、非零退出。
import json
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import PASSWORD, create_group, create_user, login
from model_platform.administration_models import Invitation, WorkspaceInvite, WorkspaceJoinRequest
from model_platform.cli import sweep_expired_invites_command
from model_platform.database import utcnow
from model_platform.errors import Problem
from model_platform.models import AuditEvent, User
from model_platform.services.workspace_invites import sweep_expired_invites


def _expire_days(app, model, item_id, days):
    with app.state.sessions() as db:
        item = db.get(model, item_id)
        item.expires_at = utcnow() - timedelta(days=days)
        db.commit()


def _create_registration_invite(admin, workspace, group_id):
    result = admin.post("/api/v1/admin/invitations", json={
        "workspace_id": workspace, "group_id": group_id, "role": "viewer", "days": 3,
    })
    assert result.status_code == 201, result.text
    return result.json()["data"]


def _create_space_invite(admin, workspace, **changes):
    payload = {"role": "viewer", "require_approval": False, "days": 7}
    payload.update(changes)
    result = admin.post(f"/api/v1/workspaces/{workspace}/invites", json=payload)
    assert result.status_code == 201, result.text
    return result.json()["data"]


def _invite_row(app, model, item_id):
    with app.state.sessions() as db:
        return db.get(model, item_id)


def test_grace_period_keeps_recently_expired_invites(app, admin, workspace):
    group = create_group(admin, name="宽限期组")
    applicant = create_user(admin, account="grace_applicant", group_id=group["id"])

    # 注册邀请：过期 3 天（宽限期内，留）、过期 8 天（宽限期外，删）。
    recent_reg = _create_registration_invite(admin, workspace, group["id"])
    old_reg = _create_registration_invite(admin, workspace, group["id"])
    _expire_days(app, Invitation, recent_reg["id"], 3)
    _expire_days(app, Invitation, old_reg["id"], 8)

    # 空间邀请：过期 3 天（留）、过期 8 天（删，关联待处理申请一并删）。
    recent_ws = _create_space_invite(admin, workspace)
    old_ws = _create_space_invite(admin, workspace, require_approval=True)
    with TestClient(app) as client:
        login(client, applicant["account"])
        pending = client.post("/api/v1/workspaces/join", json={"code": old_ws["code"]})
        assert pending.status_code == 200 and pending.json()["data"]["status"] == "pending"
    _expire_days(app, WorkspaceInvite, recent_ws["id"], 3)
    _expire_days(app, WorkspaceInvite, old_ws["id"], 8)

    with app.state.sessions() as db:
        admin_user = db.scalar(select(User).where(User.account == "owner"))
        result = sweep_expired_invites(db, admin_user)
    assert result == {"registration_deleted": 1, "workspace_deleted": 1,
                      "join_requests_deleted": 1, "workspaces": [workspace],
                      "grace_days": 7}

    assert _invite_row(app, Invitation, recent_reg["id"]) is not None
    assert _invite_row(app, Invitation, old_reg["id"]) is None
    assert _invite_row(app, WorkspaceInvite, recent_ws["id"]) is not None
    assert _invite_row(app, WorkspaceInvite, old_ws["id"]) is None
    with app.state.sessions() as db:
        assert db.scalar(select(WorkspaceJoinRequest).where(
            WorkspaceJoinRequest.invite_id == old_ws["id"])) is None


def test_grace_days_zero_deletes_all_expired(app, admin, workspace):
    group = create_group(admin, name="零宽限期组")
    expired_reg = _create_registration_invite(admin, workspace, group["id"])
    expired_ws = _create_space_invite(admin, workspace)
    _expire_days(app, Invitation, expired_reg["id"], 1)
    _expire_days(app, WorkspaceInvite, expired_ws["id"], 1)
    with app.state.sessions() as db:
        admin_user = db.scalar(select(User).where(User.account == "owner"))
        result = sweep_expired_invites(db, admin_user, grace_days=0)
    assert result["registration_deleted"] == 1 and result["workspace_deleted"] == 1
    assert result["grace_days"] == 0
    assert _invite_row(app, Invitation, expired_reg["id"]) is None
    assert _invite_row(app, WorkspaceInvite, expired_ws["id"]) is None


def test_negative_grace_days_rejected(app, admin, workspace):
    group = create_group(admin, name="负宽限期组")
    expired_reg = _create_registration_invite(admin, workspace, group["id"])
    _expire_days(app, Invitation, expired_reg["id"], 1)
    with app.state.sessions() as db:
        admin_user = db.scalar(select(User).where(User.account == "owner"))
        with pytest.raises(Problem) as excinfo:
            sweep_expired_invites(db, admin_user, grace_days=-1)
    assert excinfo.value.status == 422
    assert _invite_row(app, Invitation, expired_reg["id"]) is not None


def test_admin_sweep_endpoint_grace_days_param(app, admin, workspace):
    group = create_group(admin, name="接口宽限期组")
    expired_reg = _create_registration_invite(admin, workspace, group["id"])
    _expire_days(app, Invitation, expired_reg["id"], 1)

    # 负宽限期 422；默认宽限期 7 天不过期 1 天的邀请；显式 0 天则删。
    assert admin.post("/api/v1/admin/invitations/sweep", params={"grace_days": -1}).status_code == 422
    assert _invite_row(app, Invitation, expired_reg["id"]) is not None
    result = admin.post("/api/v1/admin/invitations/sweep")
    assert result.status_code == 200, result.text
    assert result.json()["data"] == {"registration_deleted": 0, "workspace_deleted": 0,
                                      "join_requests_deleted": 0, "workspaces": [],
                                      "grace_days": 7}
    assert _invite_row(app, Invitation, expired_reg["id"]) is not None
    result = admin.post("/api/v1/admin/invitations/sweep", params={"grace_days": 0})
    assert result.status_code == 200, result.text
    assert result.json()["data"]["registration_deleted"] == 1
    assert result.json()["data"]["grace_days"] == 0
    assert _invite_row(app, Invitation, expired_reg["id"]) is None

    member = create_user(admin, account="grace_endpoint_member")
    with TestClient(app) as client:
        login(client, member["account"])
        assert client.post("/api/v1/admin/invitations/sweep").status_code == 403


def test_cli_sweep_command_success(app, settings, admin, workspace, capsys):
    group = create_group(admin, name="CLI 清理组")
    expired_reg = _create_registration_invite(admin, workspace, group["id"])
    _expire_days(app, Invitation, expired_reg["id"], 1)
    result = sweep_expired_invites_command(settings, grace_days=0)
    assert result["registration_deleted"] == 1 and result["grace_days"] == 0
    assert json.loads(capsys.readouterr().out)["registration_deleted"] == 1
    assert _invite_row(app, Invitation, expired_reg["id"]) is None


def test_cli_sweep_command_failure_records_audit(app, settings, monkeypatch, capsys):
    import model_platform.cli as cli_module

    def _boom(*args, **kwargs):
        raise RuntimeError("清理失败（测试注入）")

    monkeypatch.setattr(cli_module, "sweep_expired_invites", _boom)
    with pytest.raises(SystemExit) as excinfo:
        sweep_expired_invites_command(settings, grace_days=0)
    assert excinfo.value.code == 1
    captured = capsys.readouterr()
    assert "SWEEP_FAILED" in captured.err
    with app.state.sessions() as db:
        event = db.scalar(select(AuditEvent).where(
            AuditEvent.action == "invitations.sweep_failed"))
    assert event is not None
    assert event.result == "failure" and event.error_code == "SWEEP_FAILED"
    assert event.target_id == "sweep" and event.workspace_id is None
    with app.state.sessions() as db:
        owner = db.scalar(select(User).where(User.account == "owner"))
    assert event.actor_id == owner.id


def test_api_sweep_failure_records_audit(app, admin, monkeypatch):
    from model_platform.api import accounts as accounts_module

    def _boom(*args, **kwargs):
        raise Problem(500, "INTERNAL_ERROR", "清理失败（测试注入）")

    monkeypatch.setattr(accounts_module, "sweep_expired_invites", _boom)
    result = admin.post("/api/v1/admin/invitations/sweep")
    assert result.status_code == 500, result.text
    with app.state.sessions() as db:
        event = db.scalar(select(AuditEvent).where(
            AuditEvent.action == "invitations.sweep_failed",
            AuditEvent.result == "failure"))
    assert event is not None and event.error_code == "INTERNAL_ERROR"
