# Stage 25-2 会话管理完善：管理端会话列表按用户筛选（user_id）与按账号/
# 姓名搜索（q），两者可组合；未知用户返回空页；非管理员仍 403。
from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import create_user, login
from model_platform.database import utcnow
from model_platform.models import SessionToken, User


def _own_session_id(app, account):
    with app.state.sessions() as db:
        user = db.scalar(select(User).where(User.account == account))
        return db.scalar(select(SessionToken).where(
            SessionToken.user_id == user.id).order_by(SessionToken.created_at.desc())).id


def test_admin_session_list_filter_by_user(app, admin):
    member = create_user(admin, account="filter_member")
    other = create_user(admin, account="filter_other")
    with TestClient(app) as member_client:
        login(member_client, member["account"])
        member_session = _own_session_id(app, member["account"])
    with TestClient(app) as other_client:
        login(other_client, other["account"])
        other_session = _own_session_id(app, other["account"])
    with app.state.sessions() as db:
        member_id = db.scalar(select(User.id).where(User.account == member["account"]))
        other_id = db.scalar(select(User.id).where(User.account == other["account"]))

    # 按用户筛选：只返回该用户的会话。
    listed = admin.get(f"/api/v1/admin/sessions?user_id={member_id}")
    assert listed.status_code == 200, listed.text
    items = listed.json()["data"]
    assert {item["id"] for item in items} == {member_session}
    assert listed.json()["pagination"]["total"] == 1
    listed = admin.get(f"/api/v1/admin/sessions?user_id={other_id}")
    assert {item["id"] for item in listed.json()["data"]} == {other_session}

    # 未知用户返回空页，不报错。
    listed = admin.get("/api/v1/admin/sessions?user_id=usr_missing")
    assert listed.status_code == 200, listed.text
    assert listed.json()["data"] == [] and listed.json()["pagination"]["total"] == 0

    # 非管理员带筛选参数仍 403。
    with TestClient(app) as member_client:
        login(member_client, member["account"])
        assert member_client.get(
            f"/api/v1/admin/sessions?user_id={member_id}").status_code == 403


def test_admin_session_list_search_by_user(app, admin):
    member = create_user(admin, account="search_member", display_name="搜索用户")
    with TestClient(app) as member_client:
        login(member_client, member["account"])
        member_session = _own_session_id(app, member["account"])

    # 按账号搜索命中，按姓名搜索命中。
    for term in ("search_member", "搜索用户", "SEARCH_MEMBER"):
        listed = admin.get(f"/api/v1/admin/sessions?q={term}")
        assert listed.status_code == 200, listed.text
        assert member_session in {item["id"] for item in listed.json()["data"]}

    # 无匹配返回空页。
    listed = admin.get("/api/v1/admin/sessions?q=不存在的用户")
    assert listed.json()["data"] == [] and listed.json()["pagination"]["total"] == 0

    # 用户筛选与搜索组合：用户对上但搜索词不对，返回空页。
    with app.state.sessions() as db:
        member_id = db.scalar(select(User.id).where(User.account == member["account"]))
    listed = admin.get(f"/api/v1/admin/sessions?user_id={member_id}&q=owner")
    assert listed.json()["data"] == []
    listed = admin.get(f"/api/v1/admin/sessions?user_id={member_id}&q=搜索用户")
    assert {item["id"] for item in listed.json()["data"]} == {member_session}
