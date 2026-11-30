# Stage 27-3 邀请列表“已过期”状态区分宽限期内/外（26-3 残留）：过期
# 未满默认 7 天宽限期显示 expired_grace（仍保留待清理），过期超过宽限期
# 显示 expired（下次清理会删除）；注册邀请与空间邀请同一口径；宽限期内
# 的过期邀请仍不可批准加入申请。
from datetime import timedelta
from types import SimpleNamespace

from fastapi.testclient import TestClient

from conftest import PASSWORD, create_group, create_user, login
from model_platform.administration_models import Invitation, WorkspaceInvite
from model_platform.database import utcnow
from model_platform.services.workspace_invites import invite_status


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


def _status_by_id(items, item_id):
    return next(item["status"] for item in items if item["id"] == item_id)


def test_invite_status_splits_grace_period_by_default(app, admin, workspace):
    group = create_group(admin, name="宽限期状态组")
    recent_reg = _create_registration_invite(admin, workspace, group["id"])
    old_reg = _create_registration_invite(admin, workspace, group["id"])
    active_reg = _create_registration_invite(admin, workspace, group["id"])
    _expire_days(app, Invitation, recent_reg["id"], 3)
    _expire_days(app, Invitation, old_reg["id"], 8)

    recent_ws = _create_space_invite(admin, workspace)
    old_ws = _create_space_invite(admin, workspace)
    active_ws = _create_space_invite(admin, workspace)
    _expire_days(app, WorkspaceInvite, recent_ws["id"], 3)
    _expire_days(app, WorkspaceInvite, old_ws["id"], 8)

    # 注册邀请列表：默认 7 天宽限期，过期 3 天为宽限期内、过期 8 天为已过宽限期。
    listed = admin.get("/api/v1/admin/invitations").json()["data"]
    assert _status_by_id(listed, recent_reg["id"]) == "expired_grace"
    assert _status_by_id(listed, old_reg["id"]) == "expired"
    assert _status_by_id(listed, active_reg["id"]) == "active"

    # 空间邀请列表：同一口径。
    listed = admin.get(f"/api/v1/workspaces/{workspace}/invites").json()["data"]
    assert _status_by_id(listed, recent_ws["id"]) == "expired_grace"
    assert _status_by_id(listed, old_ws["id"]) == "expired"
    assert _status_by_id(listed, active_ws["id"]) == "active"


def test_invite_status_explicit_grace_days():
    # 显式宽限期：grace_days=0 时过期 1 天即已过宽限期；grace_days=30 时过期 8 天仍在宽限期内。
    def invite(days_ago):
        return SimpleNamespace(revoked_at=None, expires_at=utcnow() - timedelta(days=days_ago),
                               used_count=0, max_uses=None)
    assert invite_status(invite(1), grace_days=0) == "expired"
    assert invite_status(invite(8), grace_days=30) == "expired_grace"
    assert invite_status(invite(8), grace_days=7) == "expired"
    assert invite_status(invite(0), grace_days=7) == "expired_grace"  # 刚过期仍在宽限期内
    future = SimpleNamespace(revoked_at=None, expires_at=utcnow() + timedelta(days=1),
                             used_count=0, max_uses=None)
    assert invite_status(future, grace_days=7) == "active"


def test_join_review_rejects_grace_period_expired_invite(app, admin, workspace):
    group = create_group(admin, name="宽限期审核组")
    applicant = create_user(admin, account="grace_review_applicant", group_id=group["id"])
    invite = _create_space_invite(admin, workspace, require_approval=True)
    with TestClient(app) as client:
        login(client, applicant["account"])
        res = client.post("/api/v1/workspaces/join", json={"code": invite["code"]})
        assert res.json()["data"]["status"] == "pending"
        request_id = res.json()["data"]["request_id"]
    # 邀请过期 3 天（宽限期内，仍保留），批准仍应被拒绝。
    _expire_days(app, WorkspaceInvite, invite["id"], 3)
    failed = admin.post(f"/api/v1/workspaces/{workspace}/join-requests/{request_id}/review",
                        json={"decision": "approve"})
    assert failed.status_code == 409
    assert failed.json()["error"]["code"] == "INVITE_EXPIRED"
    reqs = admin.get(f"/api/v1/workspaces/{workspace}/join-requests").json()["data"]
    assert any(item["id"] == request_id and item["status"] == "pending" for item in reqs)
