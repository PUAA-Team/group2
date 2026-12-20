"""分工四跨页检索、对比报告与服务监控。"""
import csv
from datetime import timedelta
from io import StringIO

from fastapi.testclient import TestClient

from conftest import create_user, login
from model_platform.database import new_id, utcnow
from model_platform.job_models import Job, ServiceCall
from model_platform.models import DatasetVersion, ModelVersion
from test_result_views import fixtures


def test_version_search_across_pages_and_training_partitions(app, admin, workspace):
    base, jobs, _ = fixtures(app, admin, workspace)
    with app.state.sessions() as db:
        job = db.get(Job, jobs[0])
        model = db.get(ModelVersion, job.model_version_id)
        data = db.get(DatasetVersion, job.dataset_version_id)
        mid, did = model.model_id, data.dataset_id
        for i in range(23):
            db.add(ModelVersion(id=new_id("mvr"), model_id=mid, version=f"CPU_%{i:02}", source_ref="test",
                               created_by=job.created_by, status="available" if i < 22 else "registered"))
            db.add(DatasetVersion(id=new_id("dsv"), dataset_id=did, number=100 + i, format="csv",
                filename=f"评估_{i}.csv", storage_key=f"d{i}", sha256=str(i).zfill(64), sample_count=1,
                size_bytes=10, status="available", provenance={"partition": "test"} if i == 22 else {}))
        db.commit()
    models, datasets = base + f"/models/{mid}/versions", base + f"/datasets/{did}/versions"
    for path, term in [(models, "cpu_%"), (datasets, "评估_")]:
        res = admin.get(path, params={"q": term, "page": 2}).json()
        assert res["pagination"]["total"] == 23 and len(res["data"]) == 3
        assert admin.get(path, params={"q": "___"}).json()["pagination"]["total"] == 0
    assert admin.get(datasets, params={"q": "v122"}).json()["data"][0]["number"] == 122
    url = base + "/job-versions"
    for kind, purpose, token in [("models", "service", "cpu_%"), ("datasets", "train", "评估_")]:
        args = {"kind": kind, "purpose": purpose, "q": token, "page_size": 10, "page": 3}
        res = admin.get(url, params=args).json()
        assert res["pagination"]["total"] == 22 and len(res["data"]) == 2
        assert all("storage_key" not in row for row in res["data"])
        assert admin.get(url, params={**args, "task_type": "image_classification"}).json()["pagination"]["total"] == 0
    other = admin.post("/api/v1/workspaces", json={"name": "隔离"}).json()["data"]["id"]
    assert not admin.get(url.replace(workspace, other), params=args).json()["data"]
    user = create_user(admin, allow_actions=["models.read", "services.write"], deny_actions=["datasets.read"])
    admin.post(base + "/members", json={"user_id": user["id"], "role": "editor"})
    with TestClient(app) as member:
        login(member, "member")
        assert member.get(url, params={"kind": "datasets", "purpose": "train"}).status_code == 403
        service = member.get(url, params={"kind": "models", "purpose": "service"})
        assert service.is_success and "inference_suggestion" not in service.text


def test_comparison_exports_are_scoped_ordered_and_have_valid_deltas(app, admin, workspace):
    base, jobs, _ = fixtures(app, admin, workspace)
    with app.state.sessions() as db:
        first, last = (db.get(Job, identifier) for identifier in jobs)
        first.name = "=SUM(A1)"
        first.result = {"accuracy": 0, "macro_f1": 0, "error_samples": [{"text": "must-not-export"}]}
        model = db.get(ModelVersion, last.model_version_id)
        new = ModelVersion(id=new_id("mvr"), model_id=model.model_id, version="新权重",
                           source_ref="test", created_by=first.created_by, status="available")
        db.add(new)
        db.flush()
        last.model_version_id = new.id
        last.result = {"accuracy": .125, "loss": 0.5}
        db.commit()
    path = base + "/evaluation-comparison/export"
    args = {"ids": list(reversed(jobs)), "baseline": jobs[0]}
    export = admin.get(path, params=args)
    assert export.status_code == 200 and "must-not-export" not in export.text
    report = export.json()
    assert report["baseline_id"] == jobs[0]
    assert [r["id"] for r in report["items"]] == jobs
    assert report["items"][1]["deltas"] == {"accuracy": 12.5}
    assert report["items"][0]["metrics"]["macro_f1"] == 0
    raw = admin.get(path, params={**args, "format": "csv"})
    records = list(csv.DictReader(StringIO(raw.content.decode("utf-8-sig"))))
    assert records[0]["评估名称"].startswith("'=")
    assert records[1]["准确率变化（百分点）"] == "12.5" and records[1]["Macro F1"] == ""
    assert "must-not-export" not in raw.text
    assert admin.get(path, params={**args, "baseline": "missing"}).status_code == 422
    other = admin.post("/api/v1/workspaces", json={"name": "其他空间"}).json()["data"]["id"]
    assert admin.get(path.replace(workspace, other), params=args).status_code == 404
    with app.state.sessions() as db:
        job = db.get(Job, jobs[1])
        job.config = {**job.config, "seed": 777}
        db.commit()
    assert admin.get(path, params=args).status_code == 409


def test_monitor_counts_only_recent_completions_and_redacts_worker_errors(app, admin, workspace):
    base, _, service = fixtures(app, admin, workspace)
    path = base + "/jobs/" + service
    assert admin.get(path + "/call-statistics").json()["data"]["monitor"]["success_rate"] is None
    with app.state.sessions() as db:
        job = db.get(Job, service)
        now = utcnow()
        for status, result, seconds in [("failed", {"error": "private-trace"}, 8),
                ("failed", {"code": "CALL_TIMEOUT"}, 11), ("succeeded", {}, 15),
                ("failed", {"error": "服务已结束"}, 3600), ("pending", {}, 30)]:
            at = now - timedelta(seconds=seconds)
            db.add(ServiceCall(id=new_id("cal"), created_by=job.created_by, job_id=job.id, status=status,
                result=result, input={"text": "private-input"}, created_at=at,
                completed_at=at if status != "pending" else None))
        db.commit()
    stats = admin.get(path + "/call-statistics")
    monitor = stats.json()["data"]["monitor"]
    assert monitor["completed"] == 3 and round(monitor["success_rate"], 3) == .333
    assert monitor["failure_counts"] == {"timeout": 1, "execution": 1}
    assert monitor["queue_limit"] == 32 and monitor["oldest_pending_seconds"] >= 30
    history = admin.get(path + "/call-history?status=failed")
    assert {r["failure_reason"] for r in history.json()["data"]} == {"timeout", "execution", "service_ended"}
    assert "private-" not in stats.text + history.text
    assert '"result"' not in history.text
