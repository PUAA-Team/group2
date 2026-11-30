# Stage 25-4 过期邀请定时清理：
# 后台定期任务删除已过期邀请（注册邀请未使用未撤销、空间邀请未撤销），
# 空间邀请关联的加入申请一并删除，已使用/已撤销/未过期的邀请保留；
# 管理端可手动触发，触发管理员记审计；非管理员 403。
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import PASSWORD, create_group, create_user, login
from model_platform.administration_models import Invitation, WorkspaceInvite, WorkspaceJoinRequest
from model_platform.database import utcnow
from model_platform.models import AuditEvent, User
from model_platform.services.workspace_invites import sweep_expired_invites


def _expire(app, model, item_id):
    with app.state.sessions() as db:
        item = db.get(model, item_id)
        item.expires_at = utcnow() - timedelta(days=1)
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


def test_sweep_deletes_only_expired_unused_invites(app, admin, workspace):
    group = create_group(admin, name="清理邀请组")
    applicant = create_user(admin, account="sweep_applicant", group_id=group["id"])
    consumer_expired = create_user(admin, account="sweep_consumer_expired", group_id=group["id"])
    consumer_exhausted = create_user(admin, account="sweep_consumer_exhausted", group_id=group["id"])

    # 注册邀请：过期未使用（删）、已使用（留）、已撤销（留）、有效（留）。
    expired_reg = _create_registration_invite(admin, workspace, group["id"])
    used_reg = _create_registration_invite(admin, workspace, group["id"])
    revoked_reg = _create_registration_invite(admin, workspace, group["id"])
    active_reg = _create_registration_invite(admin, workspace, group["id"])
    _expire(app, Invitation, expired_reg["id"])
    assert admin.post(f"/api/v1/admin/invitations/{revoked_reg['id']}/revoke").status_code == 200
    with TestClient(app) as anon:
        registered = anon.post("/api/v1/auth/register", json={
            "account": "sweep_used_invite", "display_name": "已用邀请用户",
            "password": PASSWORD, "invitation": used_reg["invitation"],
        })
        assert registered.status_code == 201, registered.text

    # 空间邀请：过期（删，关联待处理申请一并删）、过期且已用过一次（删）、
    # 已撤销（留）、有效（留）、已用完但未过期（留）。
    expired_ws = _create_space_invite(admin, workspace, require_approval=True)
    expired_used_ws = _create_space_invite(admin, workspace, max_uses=1)
    revoked_ws = _create_space_invite(admin, workspace)
    active_ws = _create_space_invite(admin, workspace)
    exhausted_ws = _create_space_invite(admin, workspace, max_uses=1)
    with TestClient(app) as client:
        login(client, applicant["account"])
        pending = client.post("/api/v1/workspaces/join", json={"code": expired_ws["code"]})
        assert pending.status_code == 200 and pending.json()["data"]["status"] == "pending"
        login(client, consumer_expired["account"])
        joined = client.post("/api/v1/workspaces/join", json={"code": expired_used_ws["code"]})
        assert joined.status_code == 200 and joined.json()["data"]["status"] == "joined"
        login(client, consumer_exhausted["account"])
        joined_once = client.post("/api/v1/workspaces/join", json={"code": exhausted_ws["code"]})
        assert joined_once.status_code == 200 and joined_once.json()["data"]["status"] == "joined"
    _expire(app, WorkspaceInvite, expired_ws["id"])
    _expire(app, WorkspaceInvite, expired_used_ws["id"])
    assert admin.post(f"/api/v1/workspaces/{workspace}/invites/{revoked_ws['id']}/revoke").status_code == 200

    with app.state.sessions() as db:
        admin_user = db.scalar(select(User).where(User.account == "owner"))
        result = sweep_expired_invites(db, admin_user, grace_days=0)
    assert result == {"registration_deleted": 1, "workspace_deleted": 2,
                      "join_requests_deleted": 1, "workspaces": [workspace],
                      "grace_days": 0}

    assert _invite_row(app, Invitation, expired_reg["id"]) is None
    assert _invite_row(app, Invitation, used_reg["id"]) is not None
    assert _invite_row(app, Invitation, revoked_reg["id"]) is not None
    assert _invite_row(app, Invitation, active_reg["id"]) is not None
    assert _invite_row(app, WorkspaceInvite, expired_ws["id"]) is None
    assert _invite_row(app, WorkspaceInvite, expired_used_ws["id"]) is None
    assert _invite_row(app, WorkspaceInvite, revoked_ws["id"]) is not None
    assert _invite_row(app, WorkspaceInvite, active_ws["id"]) is not None
    assert _invite_row(app, WorkspaceInvite, exhausted_ws["id"]) is not None
    with app.state.sessions() as db:
        assert db.scalar(select(WorkspaceJoinRequest).where(
            WorkspaceJoinRequest.invite_id == expired_ws["id"])) is None
        actions = {row.action for row in db.scalars(select(AuditEvent).where(
            AuditEvent.action.in_(("invitations.sweep", "workspaces.invite.sweep"))))}
    assert actions == {"invitations.sweep", "workspaces.invite.sweep"}
    # 邀请列表不再堆积过期项。
    listed = admin.get("/api/v1/admin/invitations").json()["data"]
    assert all(item["id"] != expired_reg["id"] for item in listed)
    states = {item["id"]: item["status"] for item in
              admin.get(f"/api/v1/workspaces/{workspace}/invites").json()["data"]}
    assert expired_ws["id"] not in states and expired_used_ws["id"] not in states
    assert states[revoked_ws["id"]] == "revoked" and states[active_ws["id"]] == "active"


def test_sweep_without_expired_invites_changes_nothing(app, admin, workspace):
    group = create_group(admin, name="无过期邀请组")
    active_reg = _create_registration_invite(admin, workspace, group["id"])
    active_ws = _create_space_invite(admin, workspace)
    with app.state.sessions() as db:
        admin_user = db.scalar(select(User).where(User.account == "owner"))
        result = sweep_expired_invites(db, admin_user)
    assert result == {"registration_deleted": 0, "workspace_deleted": 0,
                      "join_requests_deleted": 0, "workspaces": [],
                      "grace_days": 7}
    assert _invite_row(app, Invitation, active_reg["id"]) is not None
    assert _invite_row(app, WorkspaceInvite, active_ws["id"]) is not None
    with app.state.sessions() as db:
        assert db.scalar(select(AuditEvent).where(
            AuditEvent.action.in_(("invitations.sweep", "workspaces.invite.sweep")))) is None


def test_admin_sweep_endpoint_and_permission(app, admin, workspace):
    group = create_group(admin, name="手动清理组")
    expired_reg = _create_registration_invite(admin, workspace, group["id"])
    _expire(app, Invitation, expired_reg["id"])
    member = create_user(admin, account="sweep_endpoint_member")
    with TestClient(app) as client:
        login(client, member["account"])
        assert client.post("/api/v1/admin/invitations/sweep").status_code == 403
    result = admin.post("/api/v1/admin/invitations/sweep", params={"grace_days": 0})
    assert result.status_code == 200, result.text
    assert result.json()["data"]["registration_deleted"] == 1
    assert _invite_row(app, Invitation, expired_reg["id"]) is None
    with app.state.sessions() as db:
        assert db.scalar(select(AuditEvent).where(
            AuditEvent.action == "invitations.sweep",
            AuditEvent.target_id == workspace)) is not None
