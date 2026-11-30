from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import create_group, create_user, login
from model_platform.database import new_id
from model_platform.models import AuditEvent, User


def data(result, expected=200):
    assert result.status_code == expected, result.text
    return result.json()['data']


def seed(app, workspace, action='newthing.create'):
    """写入一条操作代码首段不在已知清单里的审计事件。"""
    with app.state.sessions() as db:
        owner = db.scalar(select(User).where(User.account == 'owner'))
        db.add(AuditEvent(id=new_id('evt'), actor_id=owner.id, workspace_id=workspace,
                          action=action, target_id='tgt-' + action,
                          created_at=datetime(2026, 11, 12, 16, tzinfo=timezone.utc)))
        db.commit()


KNOWN_CODES = ['annotations', 'assistants', 'audit', 'auth', 'data_operations',
               'dataset_versions', 'datasets', 'groups', 'invitations', 'jobs',
               'members', 'model_connections', 'model_versions', 'models',
               'parameter_templates', 'presets', 'projects', 'requests', 'resources',
               'service_keys', 'services', 'settings', 'storage', 'system',
               'users', 'workspaces']


def test_audit_object_types_lists_known_types(app, admin):
    rows = data(admin.get('/api/v1/admin/audit-object-types'))
    assert [row['code'] for row in rows] == KNOWN_CODES
    by_code = {row['code']: row['label'] for row in rows}
    assert by_code['datasets'] == '数据集'
    assert by_code['jobs'] == '作业'
    assert by_code['auth'] == '登录注册'
    assert by_code['workspaces'] == '工作空间'
    assert all(set(row) == {'code', 'label'} for row in rows)


def test_audit_object_types_includes_unlisted_prefix_from_log(app, admin, workspace):
    seed(app, workspace, 'newthing.create')
    seed(app, workspace, 'newthing.update')
    rows = data(admin.get('/api/v1/admin/audit-object-types'))
    by_code = {row['code']: row['label'] for row in rows}
    assert by_code['newthing'] == 'newthing'
    # 同一首段多条事件只出现一次，且已知清单顺序不变
    assert [row['code'] for row in rows].count('newthing') == 1
    assert [row['code'] for row in rows][:26] == KNOWN_CODES


def test_audit_object_types_requires_admin(app, admin):
    group = create_group(admin)
    create_user(admin, group_id=group['id'])
    with TestClient(app) as member:
        login(member, 'member')
        assert member.get('/api/v1/admin/audit-object-types').status_code == 403
