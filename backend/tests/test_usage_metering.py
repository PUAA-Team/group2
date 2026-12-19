from contextlib import ExitStack
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from conftest import create_user
from model_platform.assistant_models import AssistantRequest
from model_platform.administration_models import ModelConnection
from model_platform.database import new_id
from model_platform.governance_models import StoredObject
from model_platform.job_models import Execution, Job
from test_device_purposes import attach, data
from test_jobs import prepare


def copy_job(db, template, **changes):
    values = {column.name: getattr(template, column.name) for column in Job.__table__.columns}
    values.update(artifact_key=None, artifact_sha256=None, artifact_bytes=None, output_model_version_id=None,
                  preempted_by=None, gpu_count=1, mock=False, error=None, result={})
    values.update(changes)
    job = Job(**values)
    db.add(job)
    db.flush()
    return job


def test_workspace_usage_bill_includes_active_completed_cpu_and_period_filters(app, admin, workspace, monkeypatch):
    base, payload = prepare(app, admin, workspace)
    owner = data(admin.get("/api/v1/auth/session"))["user"]
    member = create_user(admin, account="usageuser", group_id=owner["group_id"])
    data(admin.post(base + "/members", json={"user_id": member["id"], "role": "editor"}))
    template = data(admin.post(base + "/jobs", json=payload), 201)
    from model_platform.services import usage_metering
    fixed_now = datetime(2026, 12, 15, 5, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(usage_metering, "utcnow", lambda: fixed_now)
    with ExitStack() as stack:
        _, node_id, _ = attach(app, admin, workspace, stack, "用量节点")
        with app.state.sessions() as db:
            template_job = db.get(Job, template["id"])
            from model_platform.compute_models import ComputeDevice
            device_id = db.scalar(select(ComputeDevice.id).where(ComputeDevice.node_id == node_id).limit(1))
            gpu_done = copy_job(
                db, template_job, id=new_id("job"), name="GPU已完成", status="succeeded", kind="train",
                device_kind="cuda", created_by=member["id"], created_at=datetime(2026, 12, 15, 1, 0, tzinfo=timezone.utc),
            )
            gpu_active = copy_job(
                db, template_job, id=new_id("job"), name="GPU运行中", status="running", kind="train",
                device_kind="cuda", created_by=member["id"], created_at=datetime(2026, 12, 15, 2, 0, tzinfo=timezone.utc),
            )
            cpu_done = copy_job(
                db, template_job, id=new_id("job"), name="CPU已完成", status="succeeded", kind="evaluate",
                device_kind="cpu", created_by=member["id"], created_at=datetime(2026, 12, 15, 3, 0, tzinfo=timezone.utc),
            )
            outside = copy_job(
                db, template_job, id=new_id("job"), name="区间外任务", status="failed", kind="train",
                device_kind="cuda", created_by=member["id"], created_at=datetime(2026, 12, 14, 1, 0, tzinfo=timezone.utc),
            )
            mock = copy_job(
                db, template_job, id=new_id("job"), name="模拟任务", status="succeeded", kind="train",
                device_kind="cuda", created_by=member["id"], created_at=datetime(2026, 12, 15, 1, 30, tzinfo=timezone.utc),
                mock=True,
            )
            for job, started, finished in [
                (gpu_done, datetime(2026, 12, 15, 2, 0, tzinfo=timezone.utc), datetime(2026, 12, 15, 3, 0, tzinfo=timezone.utc)),
                (gpu_active, datetime(2026, 12, 15, 4, 0, tzinfo=timezone.utc), None),
                (cpu_done, datetime(2026, 12, 15, 3, 0, tzinfo=timezone.utc), datetime(2026, 12, 15, 3, 30, tzinfo=timezone.utc)),
                (outside, datetime(2026, 12, 14, 2, 0, tzinfo=timezone.utc), datetime(2026, 12, 14, 2, 10, tzinfo=timezone.utc)),
                (mock, datetime(2026, 12, 15, 2, 30, tzinfo=timezone.utc), datetime(2026, 12, 15, 2, 35, tzinfo=timezone.utc)),
            ]:
                db.add(Execution(id=new_id("exe"), job_id=job.id, node_id=node_id, device_id=device_id,
                                 status="running" if finished is None else "succeeded", group_id=owner["group_id"],
                                 lease_until=fixed_now + timedelta(minutes=1), created_at=started, finished_at=finished))
            db.add(StoredObject(id="stored:in", workspace_id=workspace, owner_id=member["id"], group_id=owner["group_id"],
                                kind="dataset", object_id="ds-in", storage_key="bill/in", size_bytes=1000,
                                created_at=datetime(2026, 12, 15, 2, 0, tzinfo=timezone.utc)))
            db.add(StoredObject(id="stored:out", workspace_id=workspace, owner_id=member["id"], group_id=owner["group_id"],
                                kind="dataset", object_id="ds-out", storage_key="bill/out", size_bytes=2000,
                                created_at=datetime(2026, 12, 14, 2, 0, tzinfo=timezone.utc)))
            connection = ModelConnection(id=new_id("mcn"), name="账单连接", endpoint="https://example.com/v1",
                                         model="model", capabilities=["text"], secret_ref=None, active=True, health={},
                                         created_by=owner["id"])
            db.add(connection); db.flush()
            for confirmed_at, tokens, req_id in [
                (datetime(2026, 12, 15, 2, 0, tzinfo=timezone.utc), 120, new_id("asr")),
                (datetime(2026, 12, 14, 2, 0, tzinfo=timezone.utc), 50, new_id("asr")),
            ]:
                db.add(AssistantRequest(
                    id=req_id, workspace_id=workspace, created_by=member["id"], purpose="log_explain",
                    connection_id=connection.id, connection_revision=1, policy_revision=1, source={}, messages=[],
                    preview={}, input_digest="a" * 64, max_tokens=100, expires_at=fixed_now,
                    confirmed_at=confirmed_at, status="completed", result={}, usage={"total_tokens": tokens}, error={},
                    created_at=confirmed_at,
                ))
            db.commit()

    filtered = data(admin.get(base + "/governance/summary", params={"created_from": "2026-12-15", "created_to": "2026-12-15"}))
    assert filtered["period"] == {"created_from": "2026-12-15", "created_to": "2026-12-15", "timezone": "Asia/Shanghai"}
    usage = filtered["usage"]
    assert usage["gpu_seconds"] == 7200.0
    assert usage["gpu_active_seconds"] == 3600.0
    assert usage["gpu_completed_seconds"] == 3600.0
    assert usage["cpu_seconds"] == 1800.0
    assert usage["cpu_active_seconds"] == 0.0
    assert usage["cpu_completed_seconds"] == 1800.0
    assert usage["storage_bytes"] == 1000
    assert usage["assistant_requests"] == 1 and usage["assistant_tokens"] == 120
    assert usage["jobs"]["total"] == 3 and usage["jobs"]["active"] == 1 and usage["jobs"]["succeeded"] == 2
    bill = next(item for item in filtered["members"] if item["user_id"] == member["id"])
    assert bill["gpu_seconds"] == 7200.0 and bill["gpu_active_seconds"] == 3600.0
    assert bill["cpu_seconds"] == 1800.0 and bill["storage_bytes"] == 1000 and bill["assistant_tokens"] == 120
    assert bill["jobs"]["total"] == 3 and bill["jobs"]["active"] == 1
    invalid = admin.get(base + "/governance/summary", params={"created_from": "2026-12-16", "created_to": "2026-12-15"})
    assert invalid.status_code == 422 and invalid.json()["error"]["code"] == "INVALID_DATE_RANGE"
