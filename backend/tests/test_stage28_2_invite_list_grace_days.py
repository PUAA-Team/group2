# Stage 28-2 邀请列表接口接受 grace_days 参数（27-3 残留）：注册邀请
# 列表与空间邀请列表新增可选 grace_days 查询参数（0–365，默认 7 天），
# 与手动清理接口同一校验与默认值，展示的过期状态与清理口径对齐；
# 前端在两处邀请列表按 URL 参数透传 grace_days。
from datetime import timedelta

from conftest import create_group
from model_platform.administration_models import Invitation, WorkspaceInvite
from model_platform.database import utcnow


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


def _create_space_invite(admin, workspace):
    result = admin.post(f"/api/v1/workspaces/{workspace}/invites",
                        json={"role": "viewer", "require_approval": False, "days": 7})
    assert result.status_code == 201, result.text
    return result.json()["data"]


def _status_by_id(items, item_id):
    return next(item["status"] for item in items if item["id"] == item_id)


def test_invite_lists_accept_explicit_grace_days(app, admin, workspace):
    group = create_group(admin, name="列表宽限期组")
    recent_reg = _create_registration_invite(admin, workspace, group["id"])
    old_reg = _create_registration_invite(admin, workspace, group["id"])
    _expire_days(app, Invitation, recent_reg["id"], 3)
    _expire_days(app, Invitation, old_reg["id"], 8)
    recent_ws = _create_space_invite(admin, workspace)
    old_ws = _create_space_invite(admin, workspace)
    _expire_days(app, WorkspaceInvite, recent_ws["id"], 3)
    _expire_days(app, WorkspaceInvite, old_ws["id"], 8)

    # 显式 grace_days=0：过期 3 天即已过宽限期，两类列表均显示 expired。
    listed = admin.get("/api/v1/admin/invitations", params={"grace_days": 0}).json()["data"]
    assert _status_by_id(listed, recent_reg["id"]) == "expired"
    assert _status_by_id(listed, old_reg["id"]) == "expired"
    listed = admin.get(f"/api/v1/workspaces/{workspace}/invites", params={"grace_days": 0}).json()["data"]
    assert _status_by_id(listed, recent_ws["id"]) == "expired"
    assert _status_by_id(listed, old_ws["id"]) == "expired"

    # 显式 grace_days=30：过期 8 天仍在宽限期内，两类列表均显示 expired_grace。
    listed = admin.get("/api/v1/admin/invitations", params={"grace_days": 30}).json()["data"]
    assert _status_by_id(listed, recent_reg["id"]) == "expired_grace"
    assert _status_by_id(listed, old_reg["id"]) == "expired_grace"
    listed = admin.get(f"/api/v1/workspaces/{workspace}/invites", params={"grace_days": 30}).json()["data"]
    assert _status_by_id(listed, recent_ws["id"]) == "expired_grace"
    assert _status_by_id(listed, old_ws["id"]) == "expired_grace"


def test_invite_lists_default_grace_days_is_seven(app, admin, workspace):
    group = create_group(admin, name="列表默认宽限期组")
    recent_reg = _create_registration_invite(admin, workspace, group["id"])
    old_reg = _create_registration_invite(admin, workspace, group["id"])
    _expire_days(app, Invitation, recent_reg["id"], 3)
    _expire_days(app, Invitation, old_reg["id"], 8)
    recent_ws = _create_space_invite(admin, workspace)
    old_ws = _create_space_invite(admin, workspace)
    _expire_days(app, WorkspaceInvite, recent_ws["id"], 3)
    _expire_days(app, WorkspaceInvite, old_ws["id"], 8)

    # 不传 grace_days：默认仍为 7 天，过期 3 天宽限期内、过期 8 天已过宽限期。
    listed = admin.get("/api/v1/admin/invitations").json()["data"]
    assert _status_by_id(listed, recent_reg["id"]) == "expired_grace"
    assert _status_by_id(listed, old_reg["id"]) == "expired"
    listed = admin.get(f"/api/v1/workspaces/{workspace}/invites").json()["data"]
    assert _status_by_id(listed, recent_ws["id"]) == "expired_grace"
    assert _status_by_id(listed, old_ws["id"]) == "expired"


def test_invite_lists_reject_invalid_grace_days(admin, workspace):
    # 与清理接口同一校验：负数、超过 365、非整数均 422。
    for params in ({"grace_days": -1}, {"grace_days": 366}, {"grace_days": "abc"}):
        assert admin.get("/api/v1/admin/invitations", params=params).status_code == 422
        assert admin.get(f"/api/v1/workspaces/{workspace}/invites", params=params).status_code == 422
    # 边界值 0 与 365 合法。
    assert admin.get("/api/v1/admin/invitations", params={"grace_days": 0}).status_code == 200
    assert admin.get("/api/v1/admin/invitations", params={"grace_days": 365}).status_code == 200
    assert admin.get(f"/api/v1/workspaces/{workspace}/invites", params={"grace_days": 0}).status_code == 200
    assert admin.get(f"/api/v1/workspaces/{workspace}/invites", params={"grace_days": 365}).status_code == 200
