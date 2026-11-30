# Stage 29-1 邀请列表接口返回当前生效的 grace_days（28-2 残留）：
# 注册邀请列表与空间邀请列表响应顶层各加 grace_days 字段（默认 7 天，
# 显式传参时回显传入值）；前端选择器按接口返回回显，不再只按 URL 参数回显。
from conftest import create_group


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


def test_invite_lists_echo_default_grace_days(admin, workspace):
    # 不传 grace_days：两类列表均回显默认 7 天，data 仍为邀请数组。
    group = create_group(admin, name="宽限期回显默认组")
    _create_registration_invite(admin, workspace, group["id"])
    _create_space_invite(admin, workspace)
    body = admin.get("/api/v1/admin/invitations").json()
    assert body["grace_days"] == 7
    assert isinstance(body["data"], list) and len(body["data"]) == 1
    body = admin.get(f"/api/v1/workspaces/{workspace}/invites").json()
    assert body["grace_days"] == 7
    assert isinstance(body["data"], list) and len(body["data"]) == 1


def test_invite_lists_echo_explicit_grace_days(admin, workspace):
    # 显式传参时回显传入值：0 与 30 两档各测一次。
    group = create_group(admin, name="宽限期回显显式组")
    _create_registration_invite(admin, workspace, group["id"])
    _create_space_invite(admin, workspace)
    for value in (0, 30):
        body = admin.get("/api/v1/admin/invitations", params={"grace_days": value}).json()
        assert body["grace_days"] == value
        body = admin.get(f"/api/v1/workspaces/{workspace}/invites", params={"grace_days": value}).json()
        assert body["grace_days"] == value


def test_invite_lists_reject_invalid_grace_days_still_422(admin, workspace):
    # 校验不变：非法宽限期仍 422，不回显 grace_days。
    for params in ({"grace_days": -1}, {"grace_days": 366}, {"grace_days": "abc"}):
        assert admin.get("/api/v1/admin/invitations", params=params).status_code == 422
        assert admin.get(f"/api/v1/workspaces/{workspace}/invites", params=params).status_code == 422
