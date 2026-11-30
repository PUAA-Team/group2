import pytest
from sqlalchemy import select

from model_platform.models import AuditEvent, User
from model_platform.services import reports
from test_stage53_3_audit_export_partial import seed


def _export_events(app):
    with app.state.sessions() as db:
        return db.scalars(select(AuditEvent).where(AuditEvent.action == 'audit.export')).all()


def _new_export_event(before, after):
    """before/after 两次快照之差应恰为本次导出记的一条事件；按 id 差集取，不依赖无序返回。"""
    before_ids = {event.id for event in before}
    new = [event for event in after if event.id not in before_ids]
    assert len(new) == 1
    return new[0]


def test_audit_export_page_error_records_partial_and_reraises(app, workspace, monkeypatch):
    """分页取数中途抛错记 partial 且原异常透传（stage 54-2 核心）：第一页正常取 2 行，第二页取数抛错。"""
    seed(app, workspace, 7)
    monkeypatch.setattr(reports, 'AUDIT_EXPORT_PAGE_SIZE', 2)
    real_page = reports.audit_export_page
    calls = {'n': 0}

    def failing_page(db, q, space, status, filters, cursor, page_size, upper_bound):
        calls['n'] += 1
        if calls['n'] == 2:
            raise RuntimeError('db down')
        return real_page(db, q, space, status, filters, cursor, page_size, upper_bound)

    monkeypatch.setattr(reports, 'audit_export_page', failing_page)
    before = _export_events(app)
    with app.state.sessions() as db:
        owner = db.scalar(select(User).where(User.account == 'owner'))
        stream = reports.audit_csv_stream(db, owner, '', workspace, '', {})
        with pytest.raises(RuntimeError, match='db down'):
            b''.join(stream)
    assert calls['n'] == 2
    after = _export_events(app)
    event = _new_export_event(before, after)
    assert event.result == 'partial'
    assert event.details == {'exported_rows': 2, 'error_type': 'RuntimeError'}


def test_audit_export_page_error_with_failed_accounting_keeps_original_error(app, workspace, monkeypatch):
    """记账失败不掩盖原异常（stage 54-2 边界）：取数抛错的同时记账也抛错，透传的仍是取数原异常。"""
    seed(app, workspace, 7)
    monkeypatch.setattr(reports, 'AUDIT_EXPORT_PAGE_SIZE', 2)

    def failing_page(*args, **kwargs):
        raise RuntimeError('db down')

    def failing_audit(*args, **kwargs):
        raise RuntimeError('audit down')

    monkeypatch.setattr(reports, 'audit_export_page', failing_page)
    monkeypatch.setattr(reports, 'audit', failing_audit)
    before = _export_events(app)
    with app.state.sessions() as db:
        owner = db.scalar(select(User).where(User.account == 'owner'))
        stream = reports.audit_csv_stream(db, owner, '', workspace, '', {})
        with pytest.raises(RuntimeError, match='db down'):
            b''.join(stream)
    after = _export_events(app)
    assert len(after) == len(before)
