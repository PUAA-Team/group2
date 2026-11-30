import csv
import io
from datetime import datetime, timezone

from sqlalchemy import select

from model_platform.database import new_id
from model_platform.models import AuditEvent, User
from model_platform.services import reports


def seed(app, workspace, count=7):
    """写入 count 条分属两种对象类型的审计事件。"""
    with app.state.sessions() as db:
        owner = db.scalar(select(User).where(User.account == 'owner'))
        for index in range(count):
            action = 'datasets.create' if index % 2 == 0 else 'users.create'
            created_at = datetime(2026, 11, 10 + index, 16, tzinfo=timezone.utc)
            event = AuditEvent(id=new_id('evt'), actor_id=owner.id, workspace_id=workspace,
                               action=action, target_id=f'tgt-{index}', created_at=created_at)
            db.add(event)
        db.commit()


def parse_export(content):
    assert content.startswith(b'\xef\xbb\xbf')
    # BOM 只在文件头出现一次，后续数据页不再重复写 BOM
    assert content.count(b'\xef\xbb\xbf') == 1
    return list(csv.reader(io.StringIO(content.decode('utf-8-sig'))))


def _export_events(app):
    with app.state.sessions() as db:
        return db.scalars(select(AuditEvent).where(AuditEvent.action == 'audit.export')).all()


def _new_export_event(before, after):
    """before/after 两次快照之差应恰为本次导出记的一条事件；按 id 差集取，不依赖无序返回。"""
    before_ids = {event.id for event in before}
    new = [event for event in after if event.id not in before_ids]
    assert len(new) == 1
    return new[0]


def _workspace_event_count(app, workspace):
    with app.state.sessions() as db:
        return len(db.scalars(select(AuditEvent).where(AuditEvent.workspace_id == workspace)).all())


def test_audit_export_completed_records_one_success_event(app, workspace, monkeypatch):
    """正常导出仍只记一条完成事件（stage 53-3 回归）：result 为 success 且无 details。"""
    seed(app, workspace, 7)
    monkeypatch.setattr(reports, 'AUDIT_EXPORT_PAGE_SIZE', 2)
    expected_before = _workspace_event_count(app, workspace)
    before = _export_events(app)
    with app.state.sessions() as db:
        owner = db.scalar(select(User).where(User.account == 'owner'))
        stream = reports.audit_csv_stream(db, owner, '', workspace, '', {})
        records = parse_export(b''.join(stream))
    assert records[0] == ['时间', '操作', '操作者', '工作空间', '目标', '结果', '错误码', '请求编号']
    # 夹具本身也会在该空间写审计事件（如 workspaces.create），按空间内实际事件数算
    assert len(records) - 1 == expected_before
    targets = {row[4] for row in records[1:]}
    assert {f'tgt-{index}' for index in range(7)} <= targets
    assert 'audit.export' not in {row[1] for row in records[1:]}
    after = _export_events(app)
    event = _new_export_event(before, after)
    assert event.result == 'success'
    assert event.details is None


def test_audit_export_disconnect_records_one_partial_event_with_row_count(app, workspace, monkeypatch):
    """中途断开记一条 partial 事件且行数一致（stage 53-3 核心）：只取表头 + 第一页（2 行）就关闭生成器。"""
    seed(app, workspace, 7)
    monkeypatch.setattr(reports, 'AUDIT_EXPORT_PAGE_SIZE', 2)
    before = _export_events(app)
    with app.state.sessions() as db:
        owner = db.scalar(select(User).where(User.account == 'owner'))
        stream = reports.audit_csv_stream(db, owner, '', workspace, '', {})
        header = next(stream)
        first_page = next(stream)
        stream.close()
    records = parse_export(header + first_page)
    assert len(records) - 1 == 2
    after = _export_events(app)
    event = _new_export_event(before, after)
    assert event.result == 'partial'
    assert event.details == {'exported_rows': 2}


def test_audit_export_disconnect_after_header_only_records_zero_rows(app, workspace, monkeypatch):
    """只取表头就断开，partial 事件行数为 0（stage 53-3 边界）。"""
    seed(app, workspace, 7)
    monkeypatch.setattr(reports, 'AUDIT_EXPORT_PAGE_SIZE', 2)
    before = _export_events(app)
    with app.state.sessions() as db:
        owner = db.scalar(select(User).where(User.account == 'owner'))
        stream = reports.audit_csv_stream(db, owner, '', workspace, '', {})
        next(stream)
        stream.close()
    after = _export_events(app)
    event = _new_export_event(before, after)
    assert event.result == 'partial'
    assert event.details == {'exported_rows': 0}
