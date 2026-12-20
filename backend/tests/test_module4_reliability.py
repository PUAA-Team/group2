"""仅向进程内测试应用并发提交，所有账号、密钥及权重由夹具创建。"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import create_user, login
from model_platform.database import utcnow
from model_platform.job_models import Execution, Job, ServiceCall
from model_platform.compute_models import ComputeDevice
from model_platform.models import AuditEvent, ModelVersion
from model_platform.services.file_storage import write_atomic
from model_platform.services.call_lifecycle import sweep_timeouts
from test_controlled_model_upload import make_weights_zip
from test_jobs import node_client, prepare, submit
from test_result_views import fixtures


def issue(admin, base, job, name):
    key = admin.post(base + "/service-keys", json={"job_id": job, "name": name}).json()["data"]
    return {"Authorization": "Bearer " + key["key"]}


def burst(admin, path, headers, count):
    with ThreadPoolExecutor(max_workers=12) as pool:
        return list(pool.map(lambda i: admin.post(path, headers=headers, json={"text": f"样本{i}"}), range(count)))


def age(db, job, seconds):
    for row in db.scalars(select(ServiceCall).where(ServiceCall.job_id == job)):
        row.created_at = utcnow() - timedelta(seconds=seconds)
    db.commit()


def test_burst_queue_timeout_recovers_and_preserves_other_results(app, admin, workspace):
    base, _, job = fixtures(app, admin, workspace)
    url = "/api/inference/v1/services/" + job
    auth = issue(admin, base, job, "压测")
    responses = burst(admin, url + "/predict", auth, 48)
    assert Counter(r.status_code for r in responses) == {202: 32, 429: 16}
    assert all(r.json()["error"]["code"] == "QUEUE_FULL" for r in responses if r.status_code == 429)
    ids = {r.json()["data"]["id"] for r in responses if r.status_code == 202}
    assert len(ids) == 32
    with app.state.sessions() as db:
        age(db, job, 121)
    resumed = admin.post(url + "/predict", headers=auth, json={"text": "恢复"})
    assert resumed.status_code == 202
    old = admin.get(url + "/calls/" + ids.pop(), headers=auth).json()["data"]
    assert old["status"] == "failed" and old["result"]["code"] == "CALL_TIMEOUT"
    stats = admin.get(base + "/jobs/" + job + "/call-statistics").json()["data"]
    assert (stats["failed"], stats["pending"]) == (32, 1)


def test_rate_is_atomic_per_key_and_excludes_reads_and_rejections(app, admin, workspace):
    base, _, job = fixtures(app, admin, workspace)
    url = "/api/inference/v1/services/" + job
    first, second = [issue(admin, base, job, n) for n in ("甲", "乙")]
    with app.state.sessions() as db:
        actor = db.get(Job, job).created_by
        key = admin.get(base + "/service-keys?q=甲").json()["data"][0]["id"]
        for i in range(54):
            db.add(ServiceCall(id=f"fixture{i}", job_id=job, created_by=actor, input={},
                service_key_id=key, status="failed" if i == 0 else "succeeded"))
        db.commit()
    responses = burst(admin, url + "/predict", first, 18)
    assert Counter(r.status_code for r in responses) == {202: 6, 429: 12}
    rejected = next(r for r in responses if r.status_code == 429)
    assert rejected.json()["error"]["code"] == "KEY_RATE_LIMIT"
    assert 1 <= int(rejected.headers["Retry-After"]) <= 60
    cid = next(r for r in responses if r.status_code == 202).json()["data"]["id"]
    assert admin.get(url + "/calls/" + cid, headers=first).status_code == 200
    assert admin.post(url + "/predict", headers=second, json={"text": "乙"}).status_code == 202
    assert admin.post(base + "/jobs/" + job + "/calls", json={"text": "网页"}).status_code == 202
    def usage():
        return admin.get(base + "/service-keys?q=甲").json()["data"][0]
    row = usage()
    assert row["recorded_calls"] == 60 and row["calls_24h"] == 60 and row["calls_60s"] == 60
    assert (row["succeeded"], row["failed"], row["pending"]) == (53, 1, 6)
    with app.state.sessions() as db:
        age(db, job, 61)
    resumed = admin.post(url + "/predict", headers=first, json={"text": "恢复"})
    assert resumed.status_code == 202
    assert usage()["calls_60s"] == 1 and usage()["calls_24h"] == 61


def test_stale_call_does_not_block_worker_or_accept_late_output(app, admin, workspace):
    base, _ = prepare(app, admin, workspace)
    model = admin.get(base + "/models").json()["data"][0]
    version = admin.post(f"{base}/models/{model['id']}/versions/upload", data={"version": "v2"},
                         files={"file": ("v2.zip", make_weights_zip())}).json()["data"]
    job = submit(admin, base, {"kind": "service", "model_version_id": version["id"], "name": "超时测试"})["id"]
    with node_client(app, admin, workspace) as worker:
        lease = worker.post("/api/worker/v1/claim", json={}).json()["data"]
        path = "/api/worker/v1/executions/" + lease["execution_id"]
        assert worker.post(path + "/events", json={"seq": 1, "type": "ready", "payload": {}}).is_success
        def invoke():
            return admin.post(base + "/jobs/" + job + "/calls", json={"text": "测试"}).json()["data"]["id"]
        stale = invoke()
        with app.state.sessions() as db:
            age(db, job, 180)
        assert worker.get(path + "/control").json()["data"]["calls"] == []
        output = {"status": "succeeded", "result": {"label": "正常"}}
        late = worker.post(path + "/calls/" + stale, json=output)
        assert late.is_success and not late.json()["data"]["accepted"]
        assert admin.get(base + "/calls/" + stale).json()["data"]["result"]["code"] == "CALL_TIMEOUT"
        good = invoke()
        assert worker.post(path + "/calls/" + good, json=output).json()["data"]["accepted"]
        assert admin.get(base + "/calls/" + good).json()["data"]["status"] == "succeeded"

        # 控制端失去心跳后，Worker 再次领取任务时收回过期租约，不改写原有终态。
        waiting = invoke()
        with app.state.sessions() as db:
            execution = db.get(Execution, lease["execution_id"])
            device_id = execution.device_id
            execution.lease_until = utcnow() - timedelta(seconds=10)
            db.commit()
        next_job = submit(admin, base, {"kind": "service", "model_version_id": version["id"], "name": "恢复测试"})
        next_lease = worker.post("/api/worker/v1/claim", json={}).json()["data"]
        assert next_lease["job_id"] == next_job["id"]
        assert worker.get(path + "/control").json()["data"]["finished"]
        with app.state.sessions() as db:
            assert db.get(ComputeDevice, device_id).reserved_execution_id == next_lease["execution_id"]
            assert db.get(Job, job).status == "failed"
            assert db.get(ServiceCall, waiting).result["error"] == "执行租约超时"
            assert db.get(ServiceCall, stale).result["code"] == "CALL_TIMEOUT"
            assert db.get(ServiceCall, good).status == "succeeded"


def test_weight_download_requires_read_and_export_with_audited_outcomes(app, admin, workspace):
    base, jobs, _ = fixtures(app, admin, workspace)
    content = make_weights_zip()
    with app.state.sessions() as db:
        job = db.get(Job, jobs[0])
        job.kind = "train"
        job.artifact_key = "artifacts/example.zip"
        _, job.artifact_sha256, job.artifact_bytes = write_atomic(app.state.settings, job.artifact_key, content)
        mid = db.get(ModelVersion, job.model_version_id).model_id
        db.commit()
    versions = f"{base}/models/{mid}/versions"
    vid = admin.post(versions + "/upload", data={"version": "导入"}, files={"file": ("a.zip", content)}).json()["data"]["id"]
    paths = [versions + "/" + vid + "/download", base + "/jobs/" + jobs[0] + "/artifact"]
    requests = {}
    for name, permissions, expected in [
        ("reader", ["models.read", "training.read"], 403),
        ("exporter", ["models.download", "models.read", "training.read"], 200),
        ("blind", ["models.download"], 403),
    ]:
        user = create_user(admin, account=name, allow_actions=permissions)
        assert admin.post(base + "/members", json={"role": "viewer", "user_id": user["id"]}).is_success
        with TestClient(app) as member:
            login(member, name)
            for target, path in zip((vid, jobs[0]), paths):
                res = member.get(path)
                assert res.status_code == expected
                if expected == 200:
                    assert res.content == content
                requests[res.headers["X-Request-ID"]] = (user["id"], target, "success" if expected == 200 else "failure")
    with app.state.sessions() as db:
        rows = db.scalars(select(AuditEvent).where(AuditEvent.action == "models.download", AuditEvent.workspace_id == workspace))
        actual = {v.request_id: (v.actor_id, v.target_id, v.result) for v in rows}
        assert actual == requests


def test_custom_limits_and_unattended_recovery(app, admin, workspace):
    base, _, job = fixtures(app, admin, workspace)
    app.state.settings = replace(app.state.settings, key_calls_per_minute=1, call_timeout_seconds=5)
    auth = issue(admin, base, job, "自动回收")
    url = "/api/inference/v1/services/" + job
    response = admin.post(url + "/predict", headers=auth, json={"text": "样本"})
    cid = response.json()["data"]["id"]
    assert admin.post(url + "/predict", headers=auth, json={"text": "重复"}).status_code == 429
    with app.state.sessions() as db:
        age(db, job, 6)
    sweep_timeouts(app)
    with app.state.sessions() as db:
        call = db.get(ServiceCall, cid)
        assert call.status == "failed" and call.elapsed_ms >= 6000
        completed = call.completed_at
        age(db, job, 86401)
    sweep_timeouts(app)
    with app.state.sessions() as db:
        assert db.get(ServiceCall, cid).completed_at == completed
    stats = admin.get(base + "/service-keys").json()["data"][0]
    assert stats["limit_per_minute"] == 1 and stats["call_timeout_seconds"] == 5
    assert stats["calls_24h"] == 0 and stats["failed"] == 1


def test_browser_and_key_poll_timeout_even_before_background_sweep(app, admin, workspace):
    base, _, job = fixtures(app, admin, workspace)
    auth = issue(admin, base, job, "轮询")
    url = "/api/inference/v1/services/" + job
    cid = admin.post(url + "/predict", headers=auth, json={"text": "样本"}).json()["data"]["id"]
    web = admin.post(base + "/jobs/" + job + "/calls", json={"text": "网页"}).json()["data"]["id"]
    with app.state.sessions() as db:
        age(db, job, 121)
    for response in (admin.get(url + "/calls/" + cid, headers=auth), admin.get(base + "/calls/" + web)):
        data = response.json()["data"]
        assert data["status"] == "failed" and data["result"]["code"] == "CALL_TIMEOUT"
