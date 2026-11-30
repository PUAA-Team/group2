# Stage 23-2 工作空间邀请链接/邀请码闭环：
# 空间邀请列表状态（有效/已过期/已用完/已撤销）真实反映有效期与使用次数；
# 注册邀请可查看、可撤销，撤销后注册拒绝；
# 审核批准时关联邀请已失效返回区分错误码，申请保持待处理。
from datetime import timedelta

from fastapi.testclient import TestClient

from conftest import PASSWORD, create_group, create_user, login
from model_platform.administration_models import WorkspaceInvite
from model_platform.database import utcnow


def _expire_invite(app, invite_id):
    with app.state.sessions() as db:
        item = db.get(WorkspaceInvite, invite_id)
        item.expires_at = utcnow() - timedelta(days=1)
        db.commit()


def _create_space_invite(admin, workspace, **changes):
    payload = {"role": "viewer", "require_approval": False, "days": 7}
    payload.update(changes)
    result = admin.post(f"/api/v1/workspaces/{workspace}/invites", json=payload)
    assert result.status_code == 201, result.text
    return result.json()["data"]


def _list_space_invites(admin, workspace):
    result = admin.get(f"/api/v1/workspaces/{workspace}/invites")
    assert result.status_code == 200, result.text
    return {item["id"]: item for item in result.json()["data"]}


def test_migration_0019_round_trip(tmp_path):
    from alembic import command
    from sqlalchemy import inspect

    from model_platform.cli import alembic_config
    from model_platform.database import make_engine

    engine = make_engine(f"sqlite:///{tmp_path / 'mig.sqlite3'}")
    try:
        with engine.begin() as connection:
            config = alembic_config(connection)
            command.upgrade(config, "head")
            assert "revoked_at" in {column["name"] for column in inspect(connection).get_columns("user_invitations")}
            command.downgrade(config, "0018_execution_started")
            assert "revoked_at" not in {column["name"] for column in inspect(connection).get_columns("user_invitations")}
            command.upgrade(config, "head")
            assert "revoked_at" in {column["name"] for column in inspect(connection).get_columns("user_invitations")}
    finally:
        engine.dispose()


def test_space_invite_list_status_reflects_expiry_and_usage(app, admin, workspace):
    group = create_group(admin, name="邀请状态组")
    member = create_user(admin, account="invite_status_user", group_id=group["id"])

    active = _create_space_invite(admin, workspace)
    exhausted = _create_space_invite(admin, workspace, max_uses=1)
    expired = _create_space_invite(admin, workspace)
    revoked = _create_space_invite(admin, workspace)
    _expire_invite(app, expired["id"])
    assert admin.post(f"/api/v1/workspaces/{workspace}/invites/{revoked['id']}/revoke").status_code == 200

    with TestClient(app) as client:
        login(client, member["account"])
        joined = client.post("/api/v1/workspaces/join", json={"code": exhausted["code"]})
        assert joined.status_code == 200 and joined.json()["data"]["status"] == "joined"
        assert client.post("/api/v1/workspaces/join", json={"code": expired["code"]}).status_code == 422

    states = _list_space_invites(admin, workspace)
    assert states[active["id"]]["status"] == "active"
    assert states[exhausted["id"]]["status"] == "exhausted"
    # 27-3：过期 1 天仍在默认 7 天宽限期内，状态由 expired 改为 expired_grace。
    assert states[expired["id"]]["status"] == "expired_grace"
    assert states[revoked["id"]]["status"] == "revoked"


def test_registration_invitation_list_revoke_and_register(app, admin, workspace):
    group = create_group(admin, name="注册邀请组")
    created = admin.post("/api/v1/admin/invitations", json={
        "workspace_id": workspace, "group_id": group["id"], "role": "viewer", "days": 3,
    })
    assert created.status_code == 201, created.text
    created_data = created.json()["data"]
    assert "invitation" in created_data and "token_digest" not in created_data

    listed = admin.get("/api/v1/admin/invitations").json()["data"]
    assert any(item["id"] == created_data["id"] and item["status"] == "active"
               and item["workspace_name"] == "开发空间" for item in listed)

    revoked = admin.post(f"/api/v1/admin/invitations/{created_data['id']}/revoke")
    assert revoked.status_code == 200
    listed = admin.get("/api/v1/admin/invitations").json()["data"]
    assert any(item["id"] == created_data["id"] and item["status"] == "revoked" for item in listed)

    with TestClient(app) as anon:
        denied = anon.post("/api/v1/auth/register", json={
            "account": "revoked_invite_user", "display_name": "被撤销邀请",
            "password": PASSWORD, "invitation": created_data["invitation"],
        })
        assert denied.status_code == 422

    second = admin.post("/api/v1/admin/invitations", json={
        "workspace_id": workspace, "group_id": group["id"], "role": "editor", "days": 3,
    })
    assert second.status_code == 201, second.text
    second_data = second.json()["data"]
    with TestClient(app) as anon:
        registered = anon.post("/api/v1/auth/register", json={
            "account": "invited_user", "display_name": "受邀用户",
            "password": PASSWORD, "invitation": second_data["invitation"],
        })
        assert registered.status_code == 201, registered.text
    listed = admin.get("/api/v1/admin/invitations").json()["data"]
    assert any(item["id"] == second_data["id"] and item["status"] == "used"
               and item["used_by_account"] == "invited_user" for item in listed)


def test_registration_invitations_require_admin(app, admin, workspace):
    member = create_user(admin, account="invite_list_member")
    with TestClient(app) as client:
        login(client, member["account"])
        assert client.get("/api/v1/admin/invitations").status_code == 403
        assert client.post("/api/v1/admin/invitations/whatever/revoke").status_code == 403


def test_review_approve_with_revoked_invite_keeps_request_pending(app, admin, workspace):
    group = create_group(admin, name="审核失效组")
    applicant = create_user(admin, account="review_dead_invite", group_id=group["id"])
    invite = _create_space_invite(admin, workspace, require_approval=True)
    with TestClient(app) as client:
        login(client, applicant["account"])
        res = client.post("/api/v1/workspaces/join", json={"code": invite["code"]})
        assert res.status_code == 200 and res.json()["data"]["status"] == "pending"
        request_id = res.json()["data"]["request_id"]

    assert admin.post(f"/api/v1/workspaces/{workspace}/invites/{invite['id']}/revoke").status_code == 200
    failed = admin.post(f"/api/v1/workspaces/{workspace}/join-requests/{request_id}/review",
                        json={"decision": "approve"})
    assert failed.status_code == 409
    assert failed.json()["error"]["code"] == "INVITE_REVOKED"
    reqs = admin.get(f"/api/v1/workspaces/{workspace}/join-requests").json()["data"]
    assert any(item["id"] == request_id and item["status"] == "pending" for item in reqs)
    rejected = admin.post(f"/api/v1/workspaces/{workspace}/join-requests/{request_id}/review",
                          json={"decision": "reject"})
    assert rejected.status_code == 200 and rejected.json()["data"]["status"] == "rejected"


def test_review_approve_with_expired_invite_reports_expired(app, admin, workspace):
    group = create_group(admin, name="审核过期组")
    applicant = create_user(admin, account="review_expired_invite", group_id=group["id"])
    invite = _create_space_invite(admin, workspace, require_approval=True)
    with TestClient(app) as client:
        login(client, applicant["account"])
        res = client.post("/api/v1/workspaces/join", json={"code": invite["code"]})
        assert res.json()["data"]["status"] == "pending"
        request_id = res.json()["data"]["request_id"]
    _expire_invite(app, invite["id"])
    failed = admin.post(f"/api/v1/workspaces/{workspace}/join-requests/{request_id}/review",
                        json={"decision": "approve"})
    assert failed.status_code == 409
    assert failed.json()["error"]["code"] == "INVITE_EXPIRED"
