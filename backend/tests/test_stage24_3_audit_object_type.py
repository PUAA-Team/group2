import csv
import io
from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import create_group, create_user, login
from model_platform.database import new_id
from model_platform.models import AuditEvent, User


def data(result, expected=200):
    assert result.status_code == expected, result.text
    return result.json()['data']


def seed(app, workspace):
    """写入 4 条分属 3 个对象类型的审计事件；时间取 UTC 16:00，即业务时区次日 00:00。"""
    with app.state.sessions() as db:
        owner = db.scalar(select(User).where(User.account == 'owner'))
        rows = []
        for action, day in [('datasets.create', 10), ('datasets.update', 11),
                            ('users.create', 12), ('jobs.create', 12)]:
            event = AuditEvent(id=new_id('evt'), actor_id=owner.id, workspace_id=workspace,
                               action=action, target_id='tgt-' + action,
                               created_at=datetime(2026, 11, day, 16, tzinfo=timezone.utc))
            db.add(event); rows.append(event)
        db.commit()
    return rows


def test_audit_object_type_prefix_filter(app, admin, workspace):
    seed(app, workspace)
    rows = data(admin.get('/api/v1/admin/asset-catalog/audit', params={'object_type': 'datasets'}))
    assert {row['action'] for row in rows} == {'datasets.create', 'datasets.update'}
    assert len(rows) == 2
    rows = data(admin.get('/api/v1/admin/asset-catalog/audit', params={'object_type': 'users'}))
    assert [row['action'] for row in rows] == ['users.create']
    # 对象类型须是完整首段：'data' 不是 'datasets' 的对象类型，不命中
    assert not data(admin.get('/api/v1/admin/asset-catalog/audit', params={'object_type': 'data'}))
    # 未知对象类型返回空，不报错
    assert not data(admin.get('/api/v1/admin/asset-catalog/audit', params={'object_type': 'nope'}))
    # LIKE 通配符按字面匹配，不会放大成全表
    assert not data(admin.get('/api/v1/admin/asset-catalog/audit', params={'object_type': '%'}))
    assert not data(admin.get('/api/v1/admin/asset-catalog/audit', params={'object_type': 'datasets%'}))
    # 与精确操作代码、日期范围组合
    rows = data(admin.get('/api/v1/admin/asset-catalog/audit',
                          params={'object_type': 'datasets', 'action': 'datasets.update'}))
    assert [row['action'] for row in rows] == ['datasets.update']
    rows = data(admin.get('/api/v1/admin/asset-catalog/audit',
                          params={'object_type': 'datasets', 'created_from': '2026-11-12', 'created_to': '2026-11-12'}))
    assert [row['action'] for row in rows] == ['datasets.update']


def test_audit_export_honours_object_type_and_records_audit(app, admin, workspace):
    seed(app, workspace)
    result = admin.get('/api/v1/admin/audit-export', params={'object_type': 'datasets', 'space': workspace})
    assert result.status_code == 200, result.text
    records = list(csv.reader(io.StringIO(result.content.decode('utf-8-sig'))))
    assert records[0] == ['时间', '操作', '操作者', '工作空间', '目标', '结果', '错误码', '请求编号']
    assert {row[1] for row in records[1:]} == {'datasets.create', 'datasets.update'}
    assert len(records) == 3
    # 导出本身记一条审计
    with app.state.sessions() as db:
        exported = db.scalar(select(AuditEvent).where(AuditEvent.action == 'audit.export')
                             .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()))
        assert exported is not None and exported.workspace_id == workspace


def test_audit_export_requires_admin(app, admin, workspace):
    group = create_group(admin)
    create_user(admin, group_id=group['id'])
    with TestClient(app) as member:
        login(member, 'member')
        assert member.get('/api/v1/admin/audit-export').status_code == 403
        assert member.get('/api/v1/admin/asset-catalog/audit', params={'object_type': 'datasets'}).status_code == 403
