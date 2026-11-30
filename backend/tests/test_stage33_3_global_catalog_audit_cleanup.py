"""Stage 33-3 global_catalog 的 audit 分支清理（31-2 残留）：管理端目录审计自
31-2 起改走游标分页的 audit_catalog_page，global_catalog 的 audit 分支不再
被任何生产调用，删除该分支；工作空间审计接口本身不动。

验收：传入 kind="audit" 时 global_catalog 直接报 KeyError；datasets/jobs
分支行为不变；审计列表接口（asset-catalog/audit）仍走游标分页正常返回。"""
import pytest

from model_platform.services.administration_queries import global_catalog


def test_global_catalog_rejects_audit_kind(app, admin, workspace):
    """audit 分支已删：global_catalog 不再受理 kind="audit"，传入即 KeyError。"""
    with app.state.sessions() as db:
        with pytest.raises(KeyError):
            global_catalog(db, "audit", "", None, None, None, 1, 20, [])


def test_global_catalog_other_kinds_still_work(app, admin, workspace):
    """其余 catalog 分支行为不变：datasets 分支跨空间取数并补 workspace_name /
    actor_name，jobs 分支空表返回空页。"""
    other = admin.post('/api/v1/workspaces', json={'name': '其他空间'}).json()['data']['id']
    for space, name in [(workspace, '数据甲'), (other, '数据乙')]:
        assert admin.post(f'/api/v1/workspaces/{space}/datasets',
                          json={'name': name, 'task_type': 'text_classification'}).status_code == 201
    with app.state.sessions() as db:
        rows, pagination = global_catalog(db, "datasets", "", None, None, None, 1, 20, [])
        assert pagination['total'] == 2
        assert {row['name'] for row in rows} == {'数据甲', '数据乙'}
        assert all(row['workspace_name'] and row['actor_name'] for row in rows)
        rows, pagination = global_catalog(db, "datasets", "", other, None, None, 1, 20, [])
        assert pagination['total'] == 1 and rows[0]['name'] == '数据乙'
        rows, pagination = global_catalog(db, "jobs", "", None, None, None, 1, 20, ["train", "evaluate", "service"])
        assert rows == [] and pagination['total'] == 0


def test_audit_list_endpoint_still_works_after_cleanup(admin, workspace):
    """分支删除后审计列表接口不受影响：仍走 audit_catalog_page 游标分页，
    新建数据集产生的审计事件能查到，且 pagination 不含 total。"""
    admin.post(f'/api/v1/workspaces/{workspace}/datasets',
               json={'name': '审计甲', 'task_type': 'text_classification'})
    result = admin.get('/api/v1/admin/asset-catalog/audit', params={'space': workspace})
    assert result.status_code == 200, result.text
    body = result.json()
    assert any(row['action'] == 'datasets.create' for row in body['data'])
    assert 'total' not in body['pagination']
