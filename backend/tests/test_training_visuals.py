from datetime import datetime, timezone
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from model_platform.services.tensorboard_events import encode_events
from test_jobs import node_client, prepare, submit

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worker/src"))
from training_worker import epoch_metrics


def test_cpu_epoch_without_validation(monkeypatch):
    monkeypatch.setattr(epoch_metrics, "memory_mb", lambda: 1000)
    monkeypatch.setattr(epoch_metrics.system_metrics, "sample", lambda: (36, 250))
    monkeypatch.setattr(epoch_metrics, "time", SimpleNamespace(monotonic=iter([20, 22, 23]).__next__))
    sample = epoch_metrics.EpochMetrics({"kind": "cpu"})
    row = sample.record(1, 3, SimpleNamespace(param_groups=[{"lr": 0.002}]), 30, 0,
                        loss=0.55, val_loss=0, val_accuracy=0)
    assert row == dict(epoch=1, step=3, loss=0.55, validation_samples=0, samples_per_second=15,
                       elapsed_seconds=2, learning_rate=0.002, cpu_percent=36, ram_percent=25,
                       training_samples=30, epoch_duration_seconds=2, optimizer_steps_per_second=1.5,
                       ram_used_mb=250, ram_total_mb=1000)


def test_device_sample_selects_assigned_device(monkeypatch):
    def probe(argv, **kwargs):
        assert "--id=GPU-sample" in argv and kwargs["timeout"] == 1
        return SimpleNamespace(stdout="45, 2048, 8192\n")
    monkeypatch.setattr(epoch_metrics.subprocess, "run", probe)
    assert epoch_metrics.device_usage("nvidia:GPU-sample") == {"gpu_percent": 45, "vram_percent": 25, "vram_used_mb": 2048, "vram_total_mb": 8192}
    assert epoch_metrics.device_usage("") == {}
    def absent(*args, **kwargs):
        raise FileNotFoundError()
    monkeypatch.setattr(epoch_metrics.subprocess, "run", absent)
    assert epoch_metrics.device_usage("GPU-sample") == {}


def test_export_scoped_to_training_job(app, admin, workspace, tmp_path):
    base, payload = prepare(app, admin, workspace)
    job = submit(admin, base, payload)
    url = base + "/jobs/" + job["id"] + "/tensorboard"
    with TestClient(app) as guest:
        assert guest.get(url).status_code == 401
    assert admin.get(url.replace(workspace, "wsp_missing")).status_code == 404
    assert admin.get(url).status_code == 409
    with node_client(app, admin, workspace) as worker:
        eid = worker.post("/api/worker/v1/claim", json={}).json()["data"]["execution_id"]
        for seq, (kind, body) in enumerate([
            ("started", {}), ("log", {"message": "private-log"}),
            ("metric", {"epoch": 1, "step": 100, "loss": 0.66, "accuracy": 0.72, "private-field": 17}),
            ("metric", {"epoch": 2, "step": 200, "loss": 0.42, "accuracy": 0.85, "val_accuracy": 0.81}),
        ], 1):
            result = worker.post(f"/api/worker/v1/executions/{eid}/events",
                                 json={"type": kind, "seq": seq, "payload": body})
            assert result.status_code == 200, result.text
    response = admin.get(url)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/octet-stream"
    assert "events.out.tfevents." in response.headers["content-disposition"]
    assert b"loss/train" in response.content and b"private" not in response.content
    (tmp_path / "events.out.tfevents.api").write_bytes(response.content)


def test_tensorboard_official_reader(tmp_path):
    reader = pytest.importorskip("tensorboard.backend.event_processing.event_accumulator")
    events = [SimpleNamespace(created_at=datetime.now(timezone.utc), payload={
        "epoch": i, "step": i * 1000, "loss": 1 / i, "val_loss": 0, "learning_rate": 0.01,
        "cpu_percent": 20, "vram_percent": 22, "ram_percent": 56, "samples_per_second": 333
    }) for i in (1, 2)]
    path = tmp_path / "events.out.tfevents.test"
    path.write_bytes(encode_events(events, {"validation_samples": 0}))
    accumulator = reader.EventAccumulator(str(path)).Reload()
    assert [(p.step, p.value) for p in accumulator.Scalars("loss/train")] == [(1000, 1), (2000, 0.5)]
    assert "loss/validation" not in accumulator.Tags()["scalars"]
