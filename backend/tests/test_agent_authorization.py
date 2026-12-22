from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from conftest import create_user, login
from model_platform.assistant_models import AgentAuthorization
from model_platform.database import utcnow
from model_platform.job_models import Job, JobSubmission
from model_platform.models import AuditEvent, User
from test_jobs import prepare


def acting_member(app, admin, base):
    owner = admin.get('/api/v1/auth/session').json()['data']['user']
    member = create_user(admin, 'consentmember', group_id=owner['group_id'])
    assert admin.post(base + '/members', json={'user_id': member['id'], 'role': 'editor'}).is_success
    return member['id']


def test_query_consent_exact_limit_once_permanent_and_revocation(app, admin, workspace):
    base, _ = prepare(app, admin, workspace)
    route = base + '/agent-tools'
    body = {'tool': 'datasets', 'limit': 2}
    assert admin.post(route, json=body).json()['data']['consent_required']
    consent = admin.post(base + '/agent-authorizations', json={**body, 'mode': 'once'}).json()['data']
    assert admin.post(route, json={**body, 'limit': 1}).json()['data']['consent_required']
    assert len(admin.post(route, json=body).json()['data']['rows']) == 1
    assert admin.post(route, json=body).json()['data']['consent_required']
    assert not admin.get(base + '/agent-authorizations').json()['data']['grants']
    persistent = admin.post(base + '/agent-authorizations', json={**body, 'mode': 'always'}).json()['data']
    assert persistent['id'] == consent['id'] and persistent['expires_at'] is None
    for _ in range(2):
        assert admin.post(route, json={**body, 'limit': 1}).json()['data']['rows']
    other = admin.post('/api/v1/workspaces', json={'name': '授权隔离空间'}).json()['data']['id']
    outside = f'/api/v1/workspaces/{other}'
    assert admin.post(outside + '/agent-tools', json=body).json()['data']['consent_required']
    assert admin.post(outside + f'/agent-authorizations/{persistent["id"]}/revoke').status_code == 404
    actor = acting_member(app, admin, base)
    with TestClient(app) as member:
        login(member, 'consentmember')
        assert member.post(route, json=body).json()['data']['consent_required']
        assert member.post(base + f'/agent-authorizations/{persistent["id"]}/revoke').status_code == 404
        assert member.post(base + '/agent-authorizations', json={**body, 'mode': 'always'}).is_success
        with app.state.sessions() as db:
            db.get(User, actor).deny_actions = ['datasets.read']
            db.commit()
        assert member.post(route, json=body).status_code == 403
        assert member.post(base + '/agent-authorizations', json={**body, 'mode': 'always'}).status_code == 403
    assert admin.post(base + f'/agent-authorizations/{persistent["id"]}/revoke').is_success
    assert admin.post(route, json=body).json()['data']['consent_required']


def test_management_reads_safe_metadata_and_navigation_remains_local(app, admin, workspace):
    base, _ = prepare(app, admin, workspace)
    actor = acting_member(app, admin, base)
    for tool in ['workspace', 'members', 'users', 'permissions', 'manage_members', 'manage_users', 'hf_import', 'local_import', 'data_process']:
        body = {'tool': tool}
        assert admin.post(base + '/agent-tools', json=body).json()['data']['consent_required']
        assert admin.post(base + '/agent-authorizations', json={**body, 'mode': 'once'}).is_success
        result = admin.post(base + '/agent-tools', json=body)
        assert result.is_success
        value = result.json()['data']
        assert value['local_display'] and 'password_hash' not in result.text and 'account' not in result.text
        if tool.endswith('import') or tool.startswith('manage_') or tool == 'data_process':
            assert value['path'].startswith('/') and not value['path'].startswith('//') and value['rows'] == []
        if tool == 'hf_import':
            assert value['path'] == '/datasets/new?source=hf'
        if tool == 'members':
            assert any(row['label'] == 'consentmember' for row in value['rows'])
    with TestClient(app) as member:
        login(member, 'consentmember')
        for tool in ['manage_users', 'users', 'manage_members', 'members']:
            assert member.post(base + '/agent-authorizations', json={'tool': tool, 'mode': 'always'}).status_code == 403
    with app.state.sessions() as db:
        assert db.get(User, actor).active


def test_submit_rechecks_owner_revision_type_expiry_and_never_submits_twice(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    actor = acting_member(app, admin, base)
    draft = admin.post(base + '/jobs', json=payload)
    assert draft.status_code == 201, draft.text
    job_id = draft.json()['data']['id']
    review_url, approval_url = (base + '/agent-submissions/' + name for name in ('preview', 'confirm'))

    def review():
        res = admin.post(review_url, json={'job_id': job_id})
        assert res.status_code == 200, res.text
        value = res.json()['data']
        return value, {'grant_id': value['id'], 'nonce': value['nonce']}

    value, old = review()
    assert value['mode'] == 'once' and value['kind'] == 'train' and value['dataset']
    with TestClient(app) as member:
        login(member, 'consentmember')
        assert member.post(approval_url, json=old).status_code == 404
        assert member.post(review_url, json={'job_id': job_id}).status_code == 404
    with app.state.sessions() as db:
        job = db.get(Job, job_id)
        job.revision += 1
        assert job.status == 'draft'
        db.commit()
    assert admin.post(approval_url, json=old).json()['error']['code'] == 'DRAFT_CHANGED'
    _, next_approval = review()
    assert admin.post(approval_url, json=old).json()['error']['code'] == 'CONSENT_CHANGED'
    with app.state.sessions() as db:
        db.get(AgentAuthorization, next_approval['grant_id']).expires_at = utcnow() - timedelta(seconds=1)
        db.commit()
    assert admin.post(approval_url, json=next_approval).json()['error']['code'] == 'CONSENT_EXPIRED'
    _, rejected = review()
    assert admin.post(base + f'/agent-authorizations/{rejected["grant_id"]}/revoke').is_success
    assert admin.post(approval_url, json=rejected).json()['error']['code'] == 'CONSENT_EXPIRED'
    _, final = review()
    with app.state.sessions() as db:
        current = db.scalar(select(User).where(User.account == 'owner'))
        current.deny_actions = ['training.type.text_classification.write']
        db.commit()
    assert admin.post(approval_url, json=final).json()['error']['code'] == 'TRAINING_TYPE_FORBIDDEN'
    with app.state.sessions() as db:
        current = db.scalar(select(User).where(User.account == 'owner'))
        current.deny_actions = []
        db.commit()
    first = admin.post(approval_url, json=final)
    assert first.status_code == 200, first.text
    assert first.json()['data']['status'] == 'queued' and not first.json()['data']['already_submitted']
    again = admin.post(approval_url, json=final)
    assert again.json()['data']['already_submitted']
    with app.state.sessions() as db:
        count = db.scalar(select(func.count()).select_from(JobSubmission).where(JobSubmission.job_id == job_id))
        assert count == 1
        assert db.scalar(select(func.count()).select_from(AuditEvent).where(
            AuditEvent.action == 'agent.submit.confirm', AuditEvent.target_id == job_id)) == 1


def test_evaluation_and_service_use_public_draft_and_owned_assistant_queue(app, admin, workspace):
    from conftest import model_payload
    from test_controlled_model_upload import make_weights_zip

    base, payload = prepare(app, admin, workspace)
    model = admin.post(base + '/models', json=model_payload(name='可评估权重')).json()['data']
    upload = admin.post(base + f'/models/{model["id"]}/versions/upload', data={'version': 'checkpoint'},
        files={'file': ('weights.zip', make_weights_zip(), 'application/zip')})
    assert upload.status_code == 201, upload.text
    version = upload.json()['data']['id']
    for kind in ['evaluate', 'service']:
        body = {'kind': kind, 'name': f'{kind} 助手草稿', 'model_version_id': version}
        if kind == 'evaluate':
            body['dataset_version_id'] = payload['dataset_version_id']
        created = admin.post(base + '/jobs', json=body)
        assert created.status_code == 201, created.text
        draft = created.json()['data']
        preview = admin.post(base + '/agent-submissions/preview', json={'job_id': draft['id']})
        assert preview.status_code == 200, preview.text
        view = preview.json()['data']
        assert view['kind'] == kind and 'checkpoint' in view['model']
        assert bool(view['dataset']) == (kind == 'evaluate')
        response = admin.post(base + '/agent-submissions/confirm', json={'grant_id': view['id'], 'nonce': view['nonce']})
        assert response.status_code == 200, response.text
        assert response.json()['data']['status'] == 'queued'


def test_consent_downgrade_does_not_remove_active_authorizations(app, admin, workspace):
    import pytest
    from alembic import command
    from sqlalchemy import inspect, text
    from model_platform.cli import alembic_config

    base = f"/api/v1/workspaces/{workspace}"
    permission = admin.post(base + "/agent-authorizations", json={"tool": "workspace", "mode": "always"}).json()["data"]
    with pytest.raises(RuntimeError, match="撤销未结束的助手授权"):
        with app.state.engine.begin() as conn:
            command.downgrade(alembic_config(conn), "0022_job_device_selection")
    with app.state.engine.begin() as conn:
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0026_agent_conversation_history"
        assert "agent_authorizations" in inspect(conn).get_table_names()
        assert "agent_workflows" in inspect(conn).get_table_names()
        assert "adaptive_agent_runs" in inspect(conn).get_table_names()
    assert admin.post(base + f"/agent-authorizations/{permission['id']}/revoke").is_success
    with app.state.engine.begin() as conn:
        command.downgrade(alembic_config(conn), "0022_job_device_selection")
        assert "agent_authorizations" not in inspect(conn).get_table_names()
    with app.state.engine.begin() as conn:
        command.upgrade(alembic_config(conn), "head")
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0026_agent_conversation_history"
