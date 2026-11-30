import csv
import io
from datetime import datetime, timezone

from sqlalchemy import select

from model_platform.database import new_id
from model_platform.models import AuditEvent, User
from model_platform.services import reports


def seed(app, workspace, count=7, same_time=False):
    """写入 count 条分属两种对象类型的审计事件；same_time 时时间全部相同，专测游标对同时间戳的处理。"""
    with app.state.sessions() as db:
        owner = db.scalar(select(User).where(User.account == 'owner'))
        for index in range(count):
            action = 'datasets.create' if index % 2 == 0 else 'users.create'
            created_at = (datetime(2026, 11, 10, 16, tzinfo=timezone.utc) if same_time
                          else datetime(2026, 11, 10 + index, 16, tzinfo=timezone.utc))
            event = AuditEvent(id=new_id('evt'), actor_id=owner.id, workspace_id=workspace,
                               action=action, target_id=f'tgt-{index}', created_at=created_at)
            db.add(event)
        db.commit()


def parse_export(content):
    assert content.startswith(b'\xef\xbb\xbf')
    # BOM 只在文件头出现一次，后续数据页不再重复写 BOM
    assert content.count(b'\xef\xbb\xbf') == 1
    return list(csv.reader(io.StringIO(content.decode('utf-8-sig'))))


def _insert_new_event(app, workspace):
    """中途插入一条新审计事件（38-4：种子 helper，测试函数内不再直接构造 AuditEvent）。"""
    with app.state.sessions() as insert_db:
        owner = insert_db.scalar(select(User).where(User.account == 'owner'))
        insert_db.add(AuditEvent(id=new_id('evt'), actor_id=owner.id, workspace_id=workspace,
                                 action='datasets.create', target_id='tgt-new',
                                 created_at=datetime(2026, 11, 20, 16, tzinfo=timezone.utc)))
        insert_db.commit()


def test_audit_export_cursor_no_dup_no_missing_when_new_event_inserted_mid_export(app, admin, workspace, monkeypatch):
    """导出中途插入新事件仍不重不漏（stage 29-5 核心回归）：新事件时间最新、排在游标之前，
    偏移分页会在页边界把上页末行重复导出并丢掉最后一行，游标分页只取上页末条之后的行。"""
    seed(app, workspace, 7)
    monkeypatch.setattr(reports, 'AUDIT_EXPORT_PAGE_SIZE', 2)
    with app.state.sessions() as db:
        before = len(db.scalars(select(AuditEvent).where(AuditEvent.action == 'audit.export')).all())
        expected_before = len(db.scalars(select(AuditEvent).where(AuditEvent.workspace_id == workspace)).all())
    with app.state.sessions() as db:
        owner = db.scalar(select(User).where(User.account == 'owner'))
        stream = reports.audit_csv_stream(db, owner, '', workspace, '', {})
        chunks = [next(stream), next(stream)]
        # 结束当前读事务，让下一页查询看到随后提交的新事件（SQLite 快照隔离下同一事务看不到新提交）
        db.rollback()
        _insert_new_event(app, workspace)
        chunks.extend(stream)
        records = parse_export(b''.join(chunks))
    assert records[0] == ['时间', '操作', '操作者', '工作空间', '目标', '结果', '错误码', '请求编号']
    targets = [row[4] for row in records[1:]]
    # 导出开始前已有的事件恰好各出现一次；中途插入的新事件排在游标之前，不重取也不补进
    assert len(targets) == len(set(targets))
    assert len(records) - 1 == expected_before
    assert {f'tgt-{index}' for index in range(7)} <= set(targets)
    assert 'tgt-new' not in set(targets)
    assert 'audit.export' not in {row[1] for row in records[1:]}
    with app.state.sessions() as db:
        after = len(db.scalars(select(AuditEvent).where(AuditEvent.action == 'audit.export')).all())
    assert after == before + 1


def test_audit_export_cursor_same_timestamp_events_exported_once(app, admin, workspace, monkeypatch):
    """同时间戳事件跨页导出不重不漏：排序第二键 id 兜底，游标 (created_at, id) 能区分同一时刻的多条事件。"""
    seed(app, workspace, 5, same_time=True)
    monkeypatch.setattr(reports, 'AUDIT_EXPORT_PAGE_SIZE', 2)
    result = admin.get('/api/v1/admin/audit-export', params={'space': workspace})
    assert result.status_code == 200, result.text
    records = parse_export(result.content)
    targets = [row[4] for row in records[1:]]
    assert len(targets) == len(set(targets))
    assert {f'tgt-{index}' for index in range(5)} <= set(targets)
    with app.state.sessions() as db:
        expected = len(db.scalars(select(AuditEvent).where(AuditEvent.workspace_id == workspace)).all())
    assert len(records) == expected
    assert 'audit.export' not in {row[1] for row in records[1:]}


def test_audit_export_cursor_filters_apply_across_pages(app, admin, workspace, monkeypatch):
    seed(app, workspace, 7)
    monkeypatch.setattr(reports, 'AUDIT_EXPORT_PAGE_SIZE', 2)
    records = parse_export(admin.get('/api/v1/admin/audit-export',
                                     params={'space': workspace, 'object_type': 'datasets'}).content)
    assert {row[1] for row in records[1:]} == {'datasets.create'}
    assert len(records) == 5
    records = parse_export(admin.get('/api/v1/admin/audit-export',
                                     params={'space': workspace, 'object_type': 'users'}).content)
    assert {row[1] for row in records[1:]} == {'users.create'}
    assert len(records) == 4


def test_audit_export_cursor_empty_result_still_has_header(app, admin, workspace, monkeypatch):
    monkeypatch.setattr(reports, 'AUDIT_EXPORT_PAGE_SIZE', 2)
    records = parse_export(admin.get('/api/v1/admin/audit-export',
                                     params={'space': workspace, 'object_type': 'datasets'}).content)
    assert len(records) == 1
    assert records[0][0] == '时间'
