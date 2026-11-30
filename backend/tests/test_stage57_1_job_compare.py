"""Stage 57-1：两条训练作业并排对比（指标、配置差异与结果摘要）。"""
from sqlalchemy import select

from conftest import create_user, login
from fastapi.testclient import TestClient

from model_platform.database import new_id
from model_platform.job_models import Job
from model_platform.job_schemas import JobInput
from model_platform.models import DatasetVersion, User
from test_jobs import prepare


def fixtures(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    with app.state.sessions() as db:
        actor = db.scalar(select(User).where(User.account == 'owner'))
        version = db.get(DatasetVersion, payload['dataset_version_id'])
        config = JobInput(**payload).config.model_dump()
        jobs = []
        for index, (epochs, accuracy) in enumerate([(5, 0.82), (10, 0.91)]):
            job = Job(id=new_id('job'), workspace_id=workspace, created_by=actor.id,
                name=f'训练对比{index}', kind='train', status='succeeded',
                config={**config, 'epochs': epochs, 'seed': 42},
                model_version_id=payload['model_version_id'], dataset_version_id=version.id,
                snapshot={'task_type': 'text_classification'},
                result={'accuracy': accuracy, 'macro_f1': 0.8 + index * 0.05,
                        'loss': 0.5 - index * 0.1, 'samples': 100,
                        'labels': ['正向', '负向'], 'confusion_matrix': [[40, 10], [5, 45]]})
            db.add(job); jobs.append(job.id)
        evaluate = Job(id=new_id('job'), workspace_id=workspace, created_by=actor.id,
            name='评估对比', kind='evaluate', status='succeeded', config=config,
            model_version_id=payload['model_version_id'], dataset_version_id=version.id,
            snapshot={'task_type': 'text_classification'}, result={'accuracy': 0.5})
        db.add(evaluate); db.commit()
        return base, jobs, evaluate.id


def test_compare_returns_metrics_config_diff_and_summaries(app, admin, workspace):
    base, jobs, _ = fixtures(app, admin, workspace)
    result = admin.get(base + '/jobs/compare', params=[('job_ids', value) for value in jobs])
    assert result.status_code == 200, result.text
    data = result.json()['data']
    assert [job['name'] for job in data['jobs']] == ['训练对比0', '训练对比1']
    assert all('started_at' in job and 'is_mock' in job for job in data['jobs'])
    diff = {row['key']: row for row in data['config_diff']}
    assert diff['epochs'] == {'key': 'epochs', 'a': 5, 'b': 10, 'same': False}
    assert diff['seed']['same'] is True and diff['seed']['a'] == 42
    # 已知训练参数排前、其余按字母序。
    assert [row['key'] for row in data['config_diff']].index('epochs') < [row['key'] for row in data['config_diff']].index('seed')
    metrics = {row['key']: row for row in data['metrics']}
    assert metrics['accuracy'] == {'key': 'accuracy', 'a': 0.82, 'b': 0.91}
    assert metrics['loss'] == {'key': 'loss', 'a': 0.5, 'b': 0.4}
    assert metrics['samples'] == {'key': 'samples', 'a': 100, 'b': 100}
    assert 'perplexity' not in metrics


def test_compare_rejects_wrong_selection_and_non_train(app, admin, workspace):
    base, jobs, evaluate = fixtures(app, admin, workspace)
    assert admin.get(base + '/jobs/compare', params={'job_ids': jobs[0]}).status_code == 422
    assert admin.get(base + '/jobs/compare', params=[('job_ids', value) for value in jobs + [jobs[0]]]).status_code == 422
    assert admin.get(base + '/jobs/compare', params=[('job_ids', jobs[0]), ('job_ids', jobs[0])]).status_code == 422
    assert admin.get(base + '/jobs/compare', params=[('job_ids', jobs[0]), ('job_ids', 'job-missing')]).status_code == 404
    assert admin.get(base + '/jobs/compare', params=[('job_ids', jobs[0]), ('job_ids', evaluate)]).status_code == 422


def test_compare_rejects_other_workspace_and_nonmember(app, admin, workspace):
    base, jobs, _ = fixtures(app, admin, workspace)
    other = admin.post('/api/v1/workspaces', json={'name': '另一空间'}).json()['data']['id']
    assert admin.get(f'/api/v1/workspaces/{other}/jobs/compare', params=[('job_ids', value) for value in jobs]).status_code == 404
    create_user(admin)
    with TestClient(app) as member:
        login(member, 'member')
        assert member.get(base + '/jobs/compare', params=[('job_ids', value) for value in jobs]).status_code == 404


def test_compare_with_unfinished_job_keeps_missing_metrics_null(app, admin, workspace):
    base, jobs, _ = fixtures(app, admin, workspace)
    with app.state.sessions() as db:
        job = db.get(Job, jobs[1]); job.status = 'running'; job.result = {}; db.commit()
    result = admin.get(base + '/jobs/compare', params=[('job_ids', value) for value in jobs])
    assert result.status_code == 200, result.text
    data = result.json()['data']
    metrics = {row['key']: row for row in data['metrics']}
    assert metrics['accuracy'] == {'key': 'accuracy', 'a': 0.82, 'b': None}
    assert data['jobs'][1]['status'] == 'running'
