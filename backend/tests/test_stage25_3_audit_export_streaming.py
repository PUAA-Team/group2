import csv
import io
from datetime import datetime, timezone

from sqlalchemy import select

from model_platform.database import new_id
from model_platform.models import AuditEvent, User
from model_platform.services import reports


def seed(app, workspace, count=7):
    """写入 count 条分属两种对象类型的审计事件，时间逐日递增。"""
    with app.state.sessions() as db:
        owner = db.scalar(select(User).where(User.account == 'owner'))
        for index in range(count):
            action = 'datasets.create' if index % 2 == 0 else 'users.create'
            event = AuditEvent(id=new_id('evt'), actor_id=owner.id, workspace_id=workspace,
                               action=action, target_id=f'tgt-{index}',
                               created_at=datetime(2026, 11, 10 + index, 16, tzinfo=timezone.utc))
            db.add(event)
        db.commit()


def export_records(result):
    assert result.status_code == 200, result.text
    assert result.content.startswith(b'\xef\xbb\xbf')
    # BOM 只在文件头出现一次，后续数据页不再重复写 BOM
    assert result.content.count(b'\xef\xbb\xbf') == 1
    return list(csv.reader(io.StringIO(result.content.decode('utf-8-sig'))))


def test_audit_export_streams_all_rows_across_pages(app, admin, workspace, monkeypatch):
    seed(app, workspace, 7)
    monkeypatch.setattr(reports, 'AUDIT_EXPORT_PAGE_SIZE', 2)
    with app.state.sessions() as db:
        before = len(db.scalars(select(AuditEvent).where(AuditEvent.action == 'audit.export')).all())
    records = export_records(admin.get('/api/v1/admin/audit-export', params={'space': workspace}))
    assert records[0] == ['时间', '操作', '操作者', '工作空间', '目标', '结果', '错误码', '请求编号']
    # 命中行 = 种子 7 条 + 夹具建空间产生的 workspaces.create 等既有事件；
    # 导出后才记的 audit.export 本身不在文件里，所以总行数正好等于库里事件数
    with app.state.sessions() as db:
        expected = len(db.scalars(select(AuditEvent).where(AuditEvent.workspace_id == workspace)).all())
    assert len(records) == expected
    assert {f'tgt-{index}' for index in range(7)} <= {row[4] for row in records[1:]}
    # 本次导出事件在全部数据页输出完后才记，不会被导进文件里
    assert 'audit.export' not in {row[1] for row in records[1:]}
    with app.state.sessions() as db:
        after = len(db.scalars(select(AuditEvent).where(AuditEvent.action == 'audit.export')).all())
    assert after == before + 1


def test_audit_export_filters_apply_across_pages(app, admin, workspace, monkeypatch):
    seed(app, workspace, 7)
    monkeypatch.setattr(reports, 'AUDIT_EXPORT_PAGE_SIZE', 2)
    records = export_records(admin.get('/api/v1/admin/audit-export',
                                       params={'space': workspace, 'object_type': 'datasets'}))
    assert {row[1] for row in records[1:]} == {'datasets.create'}
    assert len(records) == 5
    records = export_records(admin.get('/api/v1/admin/audit-export',
                                       params={'space': workspace, 'object_type': 'users'}))
    assert {row[1] for row in records[1:]} == {'users.create'}
    assert len(records) == 4


def test_audit_export_empty_result_still_has_header(app, admin, workspace, monkeypatch):
    monkeypatch.setattr(reports, 'AUDIT_EXPORT_PAGE_SIZE', 2)
    records = export_records(admin.get('/api/v1/admin/audit-export',
                                       params={'space': workspace, 'object_type': 'datasets'}))
    assert len(records) == 1
    assert records[0][0] == '时间'
