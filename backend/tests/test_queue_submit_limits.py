from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import timedelta
from threading import Barrier

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from conftest import create_user, login
from model_platform.database import utcnow
from model_platform.job_models import Job, JobSubmission
from test_device_purposes import data
from test_jobs import prepare, submit


def settings(admin, **changes):
    config = data(admin.get("/api/v1/admin/settings"))
    revision = config.pop("revision")
    config.update(changes)
    return data(admin.patch("/api/v1/admin/settings", headers={"If-Match": str(revision)}, json=config))


def draft(client, base, payload, name):
    result = client.post(base + "/jobs", json={**payload, "name": name})
    assert result.status_code == 201, result.text
    return result.json()["data"]


def submit_attempt(client, base, job):
    return client.post(base + f"/jobs/{job['id']}/submit", headers={"If-Match": str(job["revision"])})


def test_platform_queue_limit_rejects_and_cancel_releases_slot(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    config = data(admin.get("/api/v1/admin/settings"))
    assert config["max_queued_jobs"] == 10000
    assert config["user_submit_limit_per_minute"] == 60
    settings(admin, max_queued_jobs=2)

    first = submit(admin, base, {**payload, "name": "排队一"})
    second = submit(admin, base, {**payload, "name": "排队二"})
    third = draft(admin, base, payload, "排队三")
    rejected = submit_attempt(admin, base, third)
    assert rejected.status_code == 429, rejected.text
    assert rejected.json()["error"]["code"] == "QUEUE_LIMIT"
    unchanged = data(admin.get(base + f"/jobs/{third['id']}"))
    assert unchanged["status"] == "draft"
    assert unchanged["revision"] == third["revision"]

    data(admin.post(base + f"/jobs/{first['id']}/stop"))
    accepted = submit_attempt(admin, base, third)
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["data"]["status"] == "queued"
    assert second["status"] == "queued"


def test_user_submit_rate_limit_is_per_user_and_not_refunded_by_cancel(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    owner = data(admin.get("/api/v1/auth/session"))["user"]
    settings(admin, user_submit_limit_per_minute=2)
    first = submit(admin, base, {**payload, "name": "频率一"})
    submit(admin, base, {**payload, "name": "频率二"})
    limited = draft(admin, base, payload, "频率三")
    rejected = submit_attempt(admin, base, limited)
    assert rejected.status_code == 429, rejected.text
    assert rejected.json()["error"]["code"] == "SUBMIT_RATE_LIMITED"

    peer = create_user(admin, account="ratepeer", group_id=owner["group_id"])
    data(admin.post(base + "/members", json={"user_id": peer["id"], "role": "editor"}))
    with TestClient(app) as peer_client:
        login(peer_client, "ratepeer")
        peer_job = submit(peer_client, base, {**payload, "name": "其他用户提交"})
        assert peer_job["status"] == "queued"

    data(admin.post(base + f"/jobs/{first['id']}/stop"))
    still_limited = submit_attempt(admin, base, limited)
    assert still_limited.status_code == 429
    assert still_limited.json()["error"]["code"] == "SUBMIT_RATE_LIMITED"

    with app.state.sessions() as db:
        for row in db.scalars(select(JobSubmission).where(JobSubmission.user_id == owner["id"])):
            row.submitted_at = utcnow() - timedelta(seconds=61)
        db.commit()
    recovered = submit_attempt(admin, base, limited)
    assert recovered.status_code == 200, recovered.text
    assert recovered.json()["data"]["status"] == "queued"


def test_concurrent_last_platform_queue_slot_admits_one_submitter(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    owner = data(admin.get("/api/v1/auth/session"))["user"]
    peer = create_user(admin, account="queuepeer", group_id=owner["group_id"])
    data(admin.post(base + "/members", json={"user_id": peer["id"], "role": "editor"}))
    settings(admin, max_queued_jobs=1, user_submit_limit_per_minute=60)
    with ExitStack() as stack:
        peer_client = stack.enter_context(TestClient(app))
        login(peer_client, "queuepeer")
        first = draft(admin, base, payload, "并发队列管理员")
        second = draft(peer_client, base, payload, "并发队列成员")
        barrier = Barrier(2, timeout=10)

        def take(client, job):
            barrier.wait()
            return submit_attempt(client, base, job)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda args: take(*args), ((admin, first), (peer_client, second))))
    statuses = sorted(result.status_code for result in results)
    assert statuses == [200, 429], [result.text for result in results]
    rejected = next(result for result in results if result.status_code == 429)
    assert rejected.json()["error"]["code"] == "QUEUE_LIMIT"
    with app.state.sessions() as db:
        assert db.scalar(select(func.count()).select_from(Job).where(Job.status == "queued")) == 1


def test_concurrent_same_user_submissions_only_admit_limit(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    settings(admin, user_submit_limit_per_minute=1, max_queued_jobs=100)
    first = draft(admin, base, payload, "同用户并发甲")
    second = draft(admin, base, payload, "同用户并发乙")
    with ExitStack() as stack:
        other = stack.enter_context(TestClient(app))
        login(other, "owner")
        barrier = Barrier(2, timeout=10)

        def take(args):
            client, job = args
            barrier.wait()
            return submit_attempt(client, base, job)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(take, ((admin, first), (other, second))))
    assert sorted(result.status_code for result in results) == [200, 429]
    rejected = next(result for result in results if result.status_code == 429)
    assert rejected.json()["error"]["code"] == "SUBMIT_RATE_LIMITED"
    with app.state.sessions() as db:
        assert db.scalar(select(func.count()).select_from(JobSubmission)) == 1
