"""Stage 34-1 工作空间审计接口改游标分页（31-2 残留）：工作空间审计列表
（GET /api/v1/workspaces/{workspace_id}/audit）不再走偏移分页，改走与管理端
目录审计（31-2）同一游标口径——排序固定 (created_at DESC, id ASC)，游标为
上页末条的 (created_at, id)，不透明字符串往返；pagination 为
{page, page_size, next_cursor, has_more}，不含 total。"""
from datetime import datetime, timezone

from sqlalchemy import select

from model_platform.database import new_id
from model_platform.models import AuditEvent, User
from test_stage29_5_audit_export_cursor import seed


def walk(admin, workspace, page_size=2):
    """从头用游标翻完整页：返回 (全部行, 页数)。"""
    rows, pages = [], 0
    params = {"page_size": page_size, "page": 1}
    cursor = None
    while True:
        if cursor:
            params["cursor"] = cursor
            params["page"] = pages + 1
        result = admin.get(f"/api/v1/workspaces/{workspace}/audit", params=params)
        assert result.status_code == 200, result.text
        body = result.json()
        rows.extend(body["data"])
        pages += 1
        cursor = body["pagination"]["next_cursor"]
        assert body["pagination"]["has_more"] == (cursor is not None)
        assert "total" not in body["pagination"], "游标分页不做全量计数，不应返回 total"
        if not cursor:
            return rows, pages


def _insert_new_event(app, workspace):
    """中途插入一条新审计事件（38-4：种子 helper，测试函数内不再直接构造 AuditEvent）。"""
    with app.state.sessions() as insert_db:
        owner = insert_db.scalar(select(User).where(User.account == 'owner'))
        insert_db.add(AuditEvent(id=new_id('evt'), actor_id=owner.id, workspace_id=workspace,
                                 action='datasets.create', target_id='tgt-new',
                                 created_at=datetime(2027, 1, 1, 16, tzinfo=timezone.utc)))
        insert_db.commit()


def test_workspace_audit_cursor_walk_no_dup_no_missing(app, admin, workspace):
    """游标翻完整页不重不漏：全部事件恰好各出现一次，顺序为 created_at 倒序、
    同时间戳按 id 正序；页数与总数一致。"""
    seed(app, workspace, 7)
    with app.state.sessions() as db:
        expected = len(db.scalars(select(AuditEvent).where(AuditEvent.workspace_id == workspace)).all())
    rows, pages = walk(admin, workspace)
    assert len(rows) == expected
    assert len({row["id"] for row in rows}) == expected
    assert {f"tgt-{index}" for index in range(7)} <= {row["target_id"] for row in rows}
    assert pages == (expected + 1) // 2
    # 倒序断言：created_at 严格递减，同时间戳 id 递增。
    for prev, cur in zip(rows, rows[1:]):
        assert prev["created_at"] > cur["created_at"] or (
            prev["created_at"] == cur["created_at"] and prev["id"] < cur["id"])


def test_workspace_audit_cursor_new_event_inserted_mid_walk(app, admin, workspace):
    """列表翻页中途插入新事件仍不重不漏：新事件时间最新、排在游标之前，
    偏移分页会在页边界把上页末行重复取回并丢掉最后一行，游标分页只取上页
    末条之后的行。"""
    seed(app, workspace, 7)
    with app.state.sessions() as db:
        expected = len(db.scalars(select(AuditEvent).where(AuditEvent.workspace_id == workspace)).all())
    params = {"page_size": 2, "page": 1}
    first = admin.get(f"/api/v1/workspaces/{workspace}/audit", params=params)
    assert first.status_code == 200, first.text
    rows = list(first.json()["data"])
    cursor = first.json()["pagination"]["next_cursor"]
    assert cursor
    _insert_new_event(app, workspace)
    pages = 1
    while cursor:
        pages += 1
        result = admin.get(f"/api/v1/workspaces/{workspace}/audit",
                           params={**params, "page": pages, "cursor": cursor})
        assert result.status_code == 200, result.text
        rows.extend(result.json()["data"])
        cursor = result.json()["pagination"]["next_cursor"]
    assert len(rows) == expected
    assert len({row["id"] for row in rows}) == expected
    assert {f"tgt-{index}" for index in range(7)} <= {row["target_id"] for row in rows}
    assert "tgt-new" not in {row["target_id"] for row in rows}


def test_workspace_audit_cursor_same_timestamp_events_once(app, admin, workspace):
    """同时间戳事件跨页不重不漏：排序第二键 id 兜底，游标 (created_at, id)
    能区分同一时刻的多条事件。"""
    seed(app, workspace, 5, same_time=True)
    rows, _ = walk(admin, workspace)
    targets = [row["target_id"] for row in rows]
    assert len(targets) == len(set(targets))
    assert {f"tgt-{index}" for index in range(5)} <= set(targets)


def test_workspace_audit_cursor_first_page_newest_first(app, admin, workspace):
    """默认不带游标时首屏为最新事件倒序：第一行即时间最晚的事件。"""
    seed(app, workspace, 3)
    body = admin.get(f"/api/v1/workspaces/{workspace}/audit",
                     params={"page_size": 2}).json()
    assert body["pagination"]["has_more"] is True
    assert body["pagination"]["next_cursor"]
    assert "total" not in body["pagination"]
    rows = body["data"]
    assert len(rows) == 2
    for prev, cur in zip(rows, rows[1:]):
        assert prev["created_at"] >= cur["created_at"]


def test_workspace_audit_cursor_invalid_cursor_422(app, admin, workspace):
    """非法游标 422：非 base64、缺分隔符、时间非法、id 为空均拒绝。"""
    for bad in ("not-a-cursor", "!!!", "aGVsbG8=", "MA=="):
        result = admin.get(f"/api/v1/workspaces/{workspace}/audit",
                           params={"cursor": bad})
        assert result.status_code == 422, (bad, result.text)
        assert result.json()["error"]["code"] == "VALIDATION_ERROR"
