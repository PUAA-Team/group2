from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from model_platform.job_schemas import EventInput
from model_platform.services.tensorboard_events import encode_events
from test_jobs import node_client, prepare, submit

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worker/src"))
from training_worker.client import WorkerError
from training_worker.executor import Executor, pending_events
from training_worker.journal import read_json, write_json
from training_worker.parameter_metrics import summarize


def event(seq, kind, payload):
    return {"seq": seq, "type": kind, "payload": payload}


def distribution():
    return {"epoch": 1, "step": 3, "tensors": [
        summarize([-2.0, 0.0, 3.0], "conv.weight", "weight", 10),
        summarize([1.0, 1.0], "conv.weight", "gradient", 10),
    ]}


def test_batch_atomic_replay_scoped_resume_and_export(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    job = submit(admin, base, payload)
    url = base + "/jobs/" + job["id"]
    with node_client(app, admin, workspace) as worker:
        execution = worker.post("/api/worker/v1/claim", json={}).json()["data"]["execution_id"]
        path = f"/api/worker/v1/executions/{execution}"
        assert worker.get(path + "/control").json()["data"]["telemetry_batch"] == 1
        started, metric, hist = event(1, "started", {}), event(2, "metric", {"epoch": 1, "loss": .7}), event(3, "distribution", distribution())
        with TestClient(app) as unauthenticated:
            assert unauthenticated.post(path + "/events/batch", json={"events": [started]}).status_code == 401
        invalid_at_end = event(3, "ready", {})
        reply = worker.post(path + "/events/batch", json={"events": [started, metric, invalid_at_end]})
        assert reply.status_code == 409, reply.text
        assert admin.get(url).json()["data"]["status"] == "preparing"
        assert not admin.get(url + "/events").json()["data"]
        assert worker.post(path + "/events/batch", json={"events": [metric]}).status_code == 409
        assert worker.post(path + "/events/batch", json={"events": [started, hist]}).status_code == 422
        assert worker.post(path + "/events/batch", json={"events": [event(1, "distribution", {
            **distribution(), "tensors": [{**distribution()["tensors"][0], "counts": [1]*16}],
        })]}).status_code == 422

        for rows in ([started, metric], [metric, hist], [started, metric, hist]):
            reply = worker.post(path + "/events/batch", json={"events": rows})
            assert reply.status_code == 200, reply.text
            assert reply.json()["data"]["next_seq"] == rows[-1]["seq"] + 1
        assert worker.post(path + "/events", json={**hist, "payload": {**distribution(), "step": 4}}).status_code == 409
        # Older single-event workers still work after batch clients.
        assert worker.post(path + "/events", json={**hist, "seq": 4}).status_code == 409
        assert worker.post(path + "/events/batch", json={"events": [event(4, "log", {"message": "a"*70000})]}).status_code == 413
        assert worker.post(path + "/events", json=event(4, "metric", {"epoch": 2, "loss": .5})).status_code == 200

    rows = admin.get(url + "/events?after=2").json()["data"]
    assert [row["seq"] for row in rows] == [3, 4]
    assert rows[0]["execution_id"] == execution and rows[0]["payload"] == distribution()
    other = admin.post("/api/v1/workspaces", json={"name": "不可见空间"}).json()["data"]["id"]
    assert admin.get(url.replace(workspace, other) + "/tensorboard").status_code == 404
    exported = admin.get(url + "/tensorboard")
    assert exported.status_code == 200
    assert b"parameters/gradient/conv.weight" in exported.content


def test_official_tensorboard_reader_counts_and_legacy_scalars(tmp_path):
    reader = pytest.importorskip("tensorboard.backend.event_processing.event_accumulator")
    snapshot = distribution()
    now = datetime.now(timezone.utc)
    events = [SimpleNamespace(created_at=now, type="metric", payload={"epoch": 1, "step": 3, "loss": .5}),
              SimpleNamespace(created_at=now, type="distribution", payload=snapshot)]
    path = tmp_path / "events.out.tfevents.observability"
    path.write_bytes(encode_events(events, {}))
    accumulator = reader.EventAccumulator(str(path)).Reload()
    assert [(p.step, p.value) for p in accumulator.Scalars("loss/train")] == [(3, .5)]
    actual = accumulator.Histograms("parameters/weight/conv.weight")[0]
    assert actual.step == 3
    assert actual.histogram_value.bucket == snapshot["tensors"][0]["counts"]
    assert actual.histogram_value.bucket_limit == snapshot["tensors"][0]["edges"]
    assert actual.histogram_value.num == 3


def test_ack_loss_replays_same_batch_then_finishes(tmp_path):
    class Client:
        def __init__(self):
            self.calls = []
        def request(self, route, body=None):
            if route.endswith("/control"):
                return {"finished": False, "stop": False, "calls": [], "telemetry_batch": 1}
            self.calls.append((route, body))
            if len(self.calls) == 1:
                raise WorkerError(0, "NETWORK_ERROR", "已落库但确认丢失")
            return {"next_seq": 4}
    eid = "exe_temp"
    client = Client()
    agent = SimpleNamespace(root=tmp_path, client=client)
    root = tmp_path / "executions" / eid
    journal = {"assignment": {"kind": "train"}, "phase": "completed", "cursor": 1}
    write_json(root / "journal.json", journal)
    raw = "".join(json.dumps(x) + "\n" for x in [
        event(1, "started", {}), event(2, "metric", {"loss": .5}), event(3, "distribution", distribution()),
    ])
    (root / "events.jsonl").write_text(raw)
    write_json(root / "result.json", {"status": "failed", "result": {}})
    ex = Executor(agent)
    with pytest.raises(WorkerError):
        ex.tick()
    assert read_json(root / "journal.json") == journal
    recovered = Executor(agent)
    recovered.tick()
    assert client.calls[0] == client.calls[1]
    assert len(client.calls[1][1]["events"]) == 2 and client.calls[-1][0].endswith("/finish")
    saved = read_json(root / "journal.json")
    assert saved["cursor"] == 3 and saved["event_offset"] == len(raw.encode()) and saved["acknowledged"]
    assert pending_events(root / "events.jsonl", saved) == ([], False)


def test_real_cpu_trainer_emits_weights_and_gradients(tmp_path):
    pytest.importorskip("torch")
    pytest.importorskip("safetensors")
    from training_worker.runner import run_job
    data = tmp_path / "data.csv"
    data.write_text("text,label\nred red,a\nred flower,a\npink red,a\nblue blue,b\nblue sky,b\nwhite blue,b\n")
    spec = {"kind": "train", "device": {"kind": "cpu"}, "run_dir": str(tmp_path), "dataset_path": str(data),
            "model_path": None, "telemetry_batch": 1, "snapshot": {"task_type": "text_classification",
            "trainer_id": "text-classifier-v1", "config": {"seed": 42, "epochs": 2, "learning_rate": .05,
                                                           "validation_ratio": .2, "batch_size": 2}}}
    path = tmp_path / "spec.json"
    write_json(path, spec)
    run_job(path)
    result = read_json(tmp_path / "result.json")
    assert result["status"] == "succeeded", result
    assert result["result"]["device"] == "cpu" and (tmp_path / "artifact.zip").exists()
    observed = [EventInput.model_validate_json(line) for line in (tmp_path / "events.jsonl").read_text().splitlines()]
    assert [row.seq for row in observed] == list(range(1, len(observed) + 1))
    metrics = [row.payload for row in observed if row.type == "metric"]
    assert len(metrics) == 2
    for metric in metrics:
        assert all(0 <= metric[k] <= 1 for k in ("val_macro_precision", "val_macro_recall", "val_macro_f1"))
        assert metric["training_samples"] == 4 and metric["validation_samples"] == 2
        assert metric["epoch_duration_seconds"] > 0 and metric["optimizer_steps_per_second"] > 0
    for key in ("macro_f1", "macro_precision", "macro_recall"):
        assert result["result"][key] == pytest.approx(metrics[-1]["val_" + key])
    payloads = [row.payload for row in observed if row.type == "distribution"]
    assert [row["step"] for row in payloads] == [2, 4]
    assert {entry["kind"] for entry in payloads[0]["tensors"]} == {"weight", "gradient"}
    weights = [next(entry for entry in row["tensors"] if entry["kind"] == "weight") for row in payloads]
    assert weights[0]["p50"] != weights[1]["p50"]


def test_real_cpu_tinycnn_samples_convolutions_without_mock(tmp_path):
    pytest.importorskip("torch")
    pytest.importorskip("safetensors")
    import io
    import zipfile
    from PIL import Image, ImageDraw
    from training_worker.runner import run_job

    file = tmp_path / "image.zip"
    with zipfile.ZipFile(file, "w") as archive:
        rows = ["filename,label"]
        for group in ("circle", "square"):
            for i in range(4):
                name = f"{group}{i}.png"
                image = Image.new("RGB", (24, 24), "black")
                draw = ImageDraw.Draw(image)
                put = draw.ellipse if group == "circle" else draw.rectangle
                put((2 + i, 3, 14 + i, 16), fill="orange" if group == "circle" else "blue")
                stream = io.BytesIO()
                image.save(stream, format="PNG")
                archive.writestr(name, stream.getvalue())
                rows.append(f"{name},{group}")
        archive.writestr("labels.csv", "\n".join(rows) + "\n")
    spec = {"kind": "train", "device": {"kind": "cpu"}, "run_dir": str(tmp_path), "dataset_path": str(file),
            "model_path": None, "telemetry_batch": 1, "snapshot": {"task_type": "image_classification",
            "trainer_id": "image-classifier-v1", "config": {"seed": 42, "epochs": 2, "learning_rate": .01,
                                                            "validation_ratio": .25, "batch_size": 2}}}
    path = tmp_path / "spec.json"
    write_json(path, spec)
    run_job(path)
    result = read_json(tmp_path / "result.json")
    assert result["status"] == "succeeded", result
    assert result["result"]["device"] == "cpu"
    events = [EventInput.model_validate_json(line) for line in (tmp_path / "events.jsonl").read_text().splitlines()]
    metrics = [row.payload for row in events if row.type == "metric"]
    assert all("val_macro_f1" in row and row["training_samples"] == 6 and row["validation_samples"] == 2
               for row in metrics)
    first = next(row.payload for row in events if row.type == "distribution")
    convolution = next(item for item in first["tensors"] if item["name"] == "0.weight" and item["kind"] == "weight")
    dense = next(item for item in first["tensors"] if item["name"] == "7.weight" and item["kind"] == "weight")
    assert convolution["elements"] == 16 * 3 * 3 * 3
    assert dense["elements"] == 512 * 2
    assert len(first["tensors"]) <= 8 and all(sum(item["counts"]) == item["samples"] for item in first["tensors"])
