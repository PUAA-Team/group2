from contextlib import ExitStack
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from model_platform.compute_models import ComputeDevice
from model_platform.database import utcnow
from model_platform.job_models import ExecutionEvent, ServiceCall
from model_platform.job_schemas import JobInput
from test_controlled_model_upload import make_weights_zip
from test_device_purposes import attach, claim, data
from test_jobs import prepare, submit


@pytest.mark.parametrize("kind,minutes", [("train", 5), ("evaluate", 5), ("service", 0),
                                          ("service", 241), ("service", 1.5), ("service", True)])
def test_idle_setting_is_bounded_and_service_only(kind, minutes):
    with pytest.raises(ValueError):
        JobInput(kind=kind, name="任务", model_version_id="m", dataset_version_id="d",
                 config={"idle_timeout_minutes": minutes})


@pytest.mark.parametrize("minutes,invoke", [(1, True), (None, True), (1, False)])
def test_idle_service_waits_for_calls_and_releases_only_after_finish(app, admin, workspace, minutes, invoke):
    base, training = prepare(app, admin, workspace)
    model = data(admin.get(base + "/models"))[0]
    version = data(admin.post(f"{base}/models/{model['id']}/versions/upload", data={"version": "v2"},
                              files={"file": ("v2.zip", make_weights_zip())}), 201)
    config = {"idle_timeout_minutes": minutes} if minutes else {}
    payload = {"kind": "service", "name": "空闲回收", "model_version_id": version["id"]}
    draft = data(admin.post(base + "/jobs", json=payload), 201)
    job_id = draft["id"]
    job_url = base + "/jobs/" + job_id
    edited = data(admin.patch(job_url, json={**payload, "config": config}, headers={"If-Match": str(draft["revision"])}))
    service = data(admin.post(job_url + "/submit", headers={"If-Match": str(edited["revision"])}))
    assert service["snapshot"]["config"].get("idle_timeout_minutes") == minutes
    filtered = base + "/jobs?kind=service&model_version_id="
    assert [job["id"] for job in data(admin.get(filtered + version["id"]))] == [job_id]
    assert not data(admin.get(filtered + training["model_version_id"]))
    with ExitStack() as stack:
        worker, _, _ = attach(app, admin, workspace, stack, "空闲测试")
        lease = claim(worker)
        path = "/api/worker/v1/executions/" + lease["execution_id"]
        data(worker.post(path + "/events", json={"seq": 1, "type": "ready", "payload": {}}))
        assert not data(worker.get(path + "/control"))["stop"]
        def deadline():
            value = data(admin.get(job_url + "/call-statistics"))["idle_stop_at"]
            return datetime.fromisoformat(value) if value else None

        initial = deadline()
        if minutes:
            assert utcnow() + timedelta(seconds=45) < initial <= utcnow() + timedelta(minutes=1)
        else:
            assert initial is None
        if not invoke:
            with app.state.sessions() as db:
                ready = db.scalar(select(ExecutionEvent).where(ExecutionEvent.execution_id == lease["execution_id"]))
                ready.created_at = utcnow() - timedelta(minutes=2)
                db.commit()
            assert data(worker.get(path + "/control"))["stop"]
            assert data(worker.post(path + "/finish", json={"status": "stopped"}))["status"] == "stopped"
            return
        key = data(admin.post(base + "/service-keys", json={"job_id": job_id, "name": "联调"}), 201)
        auth = {"Authorization": "Bearer " + key["key"]}
        api = "/api/inference/v1/services/" + job_id
        call = data(admin.post(api + "/predict", headers=auth, json={"text": "样例"}), 202)
        past = utcnow() - timedelta(minutes=2)
        with app.state.sessions() as db:
            db.scalar(select(ExecutionEvent).where(ExecutionEvent.execution_id == lease["execution_id"])).created_at = past
            db.commit()
        assert deadline() is None
        control = data(worker.get(path + "/control"))
        assert not control["stop"] and control["calls"][0]["id"] == call["id"]
        data(worker.post(path + "/calls/" + call["id"], json={"status": "succeeded", "result": {"label": "正"}}))
        result = data(admin.get(api + "/calls/" + call["id"], headers=auth))
        assert result["result"]["label"] == "正"
        expected = datetime.fromisoformat(result["completed_at"]) + timedelta(minutes=1) if minutes else None
        assert deadline() == expected
        assert not data(worker.get(path + "/control"))["stop"]
        with app.state.sessions() as db:
            db.get(ServiceCall, call["id"]).completed_at = past
            db.commit()
        assert data(worker.get(path + "/control"))["stop"] is bool(minutes)
        if not minutes:
            data(admin.post(base + "/jobs/" + job_id + "/stop"))
        assert data(worker.get(path + "/control"))["stop"]
        assert deadline() is None
        assert admin.post(api + "/predict", headers=auth, json={"text": "已停止"}).status_code == 409
        with app.state.sessions() as db:
            device = db.scalar(select(ComputeDevice).where(ComputeDevice.reserved_execution_id == lease["execution_id"]))
            assert device is not None
        assert data(worker.post(path + "/finish", json={"status": "stopped"}))["status"] == "stopped"
        next_job = submit(admin, base, training)
        assert claim(worker)["job_id"] == next_job["id"]
