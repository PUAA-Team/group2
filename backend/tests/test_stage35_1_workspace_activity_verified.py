# Stage 35-1 工作空间动态改游标分页（31-2/34-1 残留）：
# 核查结论：不改。规划前提不成立——“工作空间动态”即工作台“近期操作”，
# 是 overview() 里对 AuditEvent 的一次固定 limit(6) 取数
# （services/console.py），根本没有分页：既无 page/page_size 参数，也无
# 翻页器；每次打开工作台都重新取最新 6 条，不存在“翻页中途写入导致页边界
# 重漏”的问题。工作空间内唯一可翻页的审计面是
# GET /workspaces/{workspace_id}/audit，34-1 已改走游标分页。本文件把
# 上述核查结论钉成测试，防止后轮按同一错误前提重复立项。
from datetime import datetime, timezone

from sqlalchemy import select

from model_platform.database import new_id
from model_platform.models import AuditEvent, User


def seed(app, workspace, count=8):
    """写入 count 条审计事件，时间取 2026-12-01 起的未来日期，确保比夹具
    创建空间时写入的审计事件更新，最新 6 条必为本次种子。"""
    with app.state.sessions() as db:
        owner = db.scalar(select(User).where(User.account == 'owner'))
        for index in range(count):
            event = AuditEvent(id=new_id('evt'), actor_id=owner.id, workspace_id=workspace,
                               action='datasets.create', target_id=f'tgt-{index}',
                               created_at=datetime(2026, 12, 1 + index, 16, tzinfo=timezone.utc))
            db.add(event)
        db.commit()


def _insert_new_event(app, workspace):
    """中途插入一条新审计事件（38-4：种子 helper，测试函数内不再直接构造 AuditEvent）。"""
    with app.state.sessions() as db:
        owner = db.scalar(select(User).where(User.account == 'owner'))
        db.add(AuditEvent(id=new_id('evt'), actor_id=owner.id, workspace_id=workspace,
                          action='datasets.create', target_id='tgt-new',
                          created_at=datetime(2026, 12, 20, 16, tzinfo=timezone.utc)))
        db.commit()


def test_overview_activity_is_fixed_latest_six_without_pagination(app, admin, workspace):
    """工作台动态是固定取最新 6 条的快照，没有分页：响应无 pagination，
    行数恒为 6 且为时间倒序的最新 6 条，行不带 details（33-4 口径）。"""
    seed(app, workspace, 8)
    result = admin.get(f"/api/v1/workspaces/{workspace}/overview")
    assert result.status_code == 200, result.text
    body = result.json()
    assert "pagination" not in body, "overview 不分页，不应返回 pagination"
    activity = body["data"]["activity"]
    assert len(activity) == 6
    assert [item["target_id"] for item in activity] == [f"tgt-{index}" for index in range(7, 1, -1)]
    assert all("details" not in item for item in activity)


def test_overview_activity_window_shifts_without_stale_page_state(app, admin, workspace):
    """新事件写入后再次打开工作台即取到新的最新 6 条（新事件置顶、最旧
    一条滑出窗口），无重复、无页状态可过期——没有翻页，就没有页边界问题。"""
    seed(app, workspace, 8)
    before = admin.get(f"/api/v1/workspaces/{workspace}/overview").json()["data"]["activity"]
    assert [item["target_id"] for item in before] == [f"tgt-{index}" for index in range(7, 1, -1)]
    _insert_new_event(app, workspace)
    after = admin.get(f"/api/v1/workspaces/{workspace}/overview").json()["data"]["activity"]
    targets = [item["target_id"] for item in after]
    assert targets == ['tgt-new'] + [f'tgt-{index}' for index in range(7, 2, -1)]
    assert len(targets) == len(set(targets))


def test_workspace_audit_endpoint_already_uses_cursor_pagination(app, admin, workspace):
    """工作空间内唯一可翻页的审计面 GET /workspaces/{id}/audit 已在 34-1
    改走游标分页：pagination 含 next_cursor/has_more 且不含 total。"""
    seed(app, workspace, 8)
    result = admin.get(f"/api/v1/workspaces/{workspace}/audit", params={"page_size": 2})
    assert result.status_code == 200, result.text
    pagination = result.json()["pagination"]
    assert "total" not in pagination, "游标分页不做全量计数，不应返回 total"
    assert pagination["has_more"] is True
    assert pagination["next_cursor"]
