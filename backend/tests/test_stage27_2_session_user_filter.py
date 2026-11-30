# Stage 27-2 会话页用户筛选下拉改分页/搜索加载（25-2 残留）：管理端
# 会话页不再取用户全量，下拉只放与输入匹配的第一页用户（20 条），已选
# 中的用户单查一条置顶回显；后端新增 GET /admin/users/{user_id} 供回显，
# 用户列表已有 q 搜索与分页参数复用。
from fastapi.testclient import TestClient

from conftest import create_user, login


def test_get_single_user(app, admin):
    member = create_user(admin, account="picker_member", display_name="筛选成员")

    # 单查一条返回该用户。
    result = admin.get(f"/api/v1/admin/users/{member['id']}")
    assert result.status_code == 200, result.text
    assert result.json()["data"]["account"] == "picker_member"
    assert result.json()["data"]["display_name"] == "筛选成员"

    # 未知用户 404。
    assert admin.get("/api/v1/admin/users/usr_missing").status_code == 404

    # 非管理员 403。
    with TestClient(app) as member_client:
        login(member_client, member["account"])
        assert member_client.get(f"/api/v1/admin/users/{member['id']}").status_code == 403


def test_list_users_search_hits_and_pagination(app, admin):
    first = create_user(admin, account="picker_alpha", display_name="筛选甲")
    second = create_user(admin, account="picker_beta", display_name="筛选乙")
    third = create_user(admin, account="picker_gamma", display_name="筛选丙")

    # 按账号搜索命中，按姓名搜索命中，大小写不敏感。
    for term in ("picker_alpha", "筛选乙", "PICKER_GAMMA"):
        result = admin.get(f"/api/v1/admin/users?q={term}")
        assert result.status_code == 200, result.text
        accounts = {item["account"] for item in result.json()["data"]}
        assert accounts == {"picker_alpha"} if term == "picker_alpha" else \
            accounts == {"picker_beta"} if term == "筛选乙" else accounts == {"picker_gamma"}

    # 无匹配返回空页。
    result = admin.get("/api/v1/admin/users?q=picker_不存在")
    assert result.json()["data"] == [] and result.json()["pagination"]["total"] == 0

    # 分页加载：page_size=2 时第一页 2 条、第二页含剩余条目，总数一致，
    # 两页不重叠。
    first_page = admin.get("/api/v1/admin/users?q=picker_&page=1&page_size=2")
    second_page = admin.get("/api/v1/admin/users?q=picker_&page=2&page_size=2")
    assert first_page.status_code == 200 and second_page.status_code == 200
    assert first_page.json()["pagination"]["total"] == 3
    assert len(first_page.json()["data"]) == 2 and len(second_page.json()["data"]) == 1
    assert {item["id"] for item in first_page.json()["data"]} | {item["id"] for item in second_page.json()["data"]} == {first["id"], second["id"], third["id"]}
    assert not ({item["id"] for item in first_page.json()["data"]} & {item["id"] for item in second_page.json()["data"]})
