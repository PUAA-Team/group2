from datetime import datetime, timezone
import io
import json
from types import SimpleNamespace

import pytest
from PIL import Image

from model_platform.services.tensorboard_events import encode_events, encode_final_result
from test_jobs import fake_artifact, node_client, prepare, submit
from test_tensorboard_viewer import wait_response
from test_training_observability import event
from training_worker.client import WorkerError
from training_worker.executor import Executor, pending_events
from training_worker.journal import read_json, write_json


def final_result(task, **changes):
    job = dict(kind="train", mock=False, status="succeeded",
               snapshot={"task_type": task}, result={
                   "validation_samples": 4, "training_samples": 6,
                   "accuracy": .75, "macro_f1": .7, "macro_precision": .8, "macro_recall": .75,
                   "validation_loss": .5, "labels": ["PRIVATE LABEL", "another"],
                   "confusion_matrix": [[2, 1], [0, 1]],
               })
    job.update(changes)
    return SimpleNamespace(**job)


def test_standard_final_summary_and_safe_matrix(tmp_path):
    from tensorboard.backend.event_processing.event_accumulator import EventAccumulator
    now = datetime.now(timezone.utc)
    classification = final_result("text_classification")
    path = tmp_path / "events.out.tfevents.aggregate"
    path.write_bytes(encode_final_result(classification, now, 9, include_header=True))
    accumulator = EventAccumulator(str(path)).Reload()
    assert accumulator.Scalars("final/validation/accuracy")[0].value == pytest.approx(.75)
    assert accumulator.Scalars("final/validation/macro_f1")[0].step == 9
    image = accumulator.Images("final/validation/confusion_matrix")[0]
    assert image.step == 9
    with Image.open(io.BytesIO(image.encoded_image_string)) as png:
        assert png.format == "PNG" and png.mode == "RGB" and max(png.size) <= 860
    assert b"PRIVATE LABEL" not in path.read_bytes()

    segmentation = final_result("image_segmentation", result={
        "validation_samples": 1, "valid_pixels": 100, "mean_iou": .5, "foreground_dice": .6,
        "labels": ["background", "foreground"], "confusion_matrix": [[60, 15], [5, 20]],
        "segmentation_examples": ["SECRET USER IMAGE"],
    })
    other = tmp_path / "events.out.tfevents.segmentation"
    other.write_bytes(encode_final_result(segmentation, now, 3, include_header=True))
    accumulator = EventAccumulator(str(other)).Reload()
    assert accumulator.Scalars("final/validation/mean_iou")[0].value == pytest.approx(.5)
    assert accumulator.Images("final/validation/confusion_matrix")
    assert b"SECRET USER IMAGE" not in other.read_bytes()
    segmentation.result["valid_pixels"] = 101
    assert b"confusion_matrix" not in encode_final_result(segmentation, now, 3)
    classification.result["validation_samples"] = 0
    assert b"final/validation/accuracy" not in encode_final_result(classification, now, 9)
    classification.status = "running"
    assert encode_final_result(classification, now, 9) == b""


def test_live_and_export_completed_result_matrix(app, admin, workspace, tmp_path):
    from tensorboard.backend.event_processing.event_accumulator import EventAccumulator
    base, payload = prepare(app, admin, workspace)
    job = submit(admin, base, payload)
    api = f"{base}/jobs/{job['id']}/tensorboard"
    root = api + "/view/"
    with node_client(app, admin, workspace) as worker:
        execution = worker.post("/api/worker/v1/claim", json={}).json()["data"]["execution_id"]
        prefix = f"/api/worker/v1/executions/{execution}"
        assert worker.post(prefix + "/events/batch", json={"events": [
            event(1, "started", {}), event(2, "metric", {"epoch": 1, "step": 3, "loss": .8,
                                                       "val_macro_f1": .6, "training_samples": 6}),
        ]}).status_code == 200
        assert admin.get(root).status_code == 200
        assert "confusion_matrix" not in admin.get(root + "data/plugin/images/tags").text
        assert worker.post(prefix + "/artifact", files={"file": ("artifact.zip", fake_artifact())}).status_code == 200
        assert worker.post(prefix + "/finish", json={"status": "succeeded",
                           "result": final_result("text_classification").result}).status_code == 200
        images = wait_response(admin, root + "data/plugin/images/tags", lambda r: "confusion_matrix" in r.text)
        assert "PRIVATE LABEL" not in images.text
        slot = app.state.tensorboard_pool.viewers[(workspace, job["id"])]
        accumulator = EventAccumulator(str(slot.eventfile)).Reload()
        assert accumulator.Images("final/validation/confusion_matrix")[0].step == 3
        assert accumulator.Scalars("final/validation/accuracy")[0].value == pytest.approx(.75)
        assert accumulator.Scalars("f1/macro_validation")[0].value == pytest.approx(.6)
        # Repeated fresh requests must never emit a second finalized snapshot.
        wait_response(admin, root + "data/plugin/scalars/tags", lambda r: "final/validation/accuracy" in r.text)
        assert len(EventAccumulator(str(slot.eventfile)).Reload().Images("final/validation/confusion_matrix")) == 1
        export = admin.get(api)
        assert export.status_code == 200
        output = tmp_path / "events.out.tfevents.export"
        output.write_bytes(export.content)
        assert len(EventAccumulator(str(output)).Reload().Images("final/validation/confusion_matrix")) == 1


def test_worker_catchup_three_batches_and_ack_loss(tmp_path, monkeypatch):
    from training_worker import executor
    monkeypatch.setattr(executor, "EVENT_DRAIN_SECONDS", 100)
    class Client:
        def __init__(self):
            self.sent = []
            self.acked = set()
            self.lost = False

        def request(self, route, body):
            rows = body["events"] if route.endswith("/batch") else [body]
            seqs = [row["seq"] for row in rows]
            self.sent.append(seqs)
            self.acked.update(seqs)
            if seqs[0] == 25 and not self.lost:
                self.lost = True
                raise WorkerError(0, "NETWORK_ERROR", "server ACK lost")
            return {"next_seq": seqs[-1] + 1}

    client = Client()
    agent = SimpleNamespace(root=tmp_path, client=client)
    root = tmp_path / "executions" / "test"
    root.mkdir(parents=True)
    journal = {"cursor": 0, "assignment": {"kind": "train"}}
    write_json(root / "journal.json", journal)
    raw = "".join(json.dumps(event(i, "metric", {"loss": .5})) + "\n" for i in range(1, 121))
    (root / "events.jsonl").write_text(raw)
    worker = Executor(agent)
    with pytest.raises(WorkerError):
        worker._flush_events(root, "/executions/test", journal, True)
    saved = read_json(root / "journal.json")
    assert saved["cursor"] == 24 and client.sent[-1][0] == 25
    worker = Executor(agent)
    worker._flush_events(root, "/executions/test", saved, True)
    assert [batch[0] for batch in client.sent] == [1, 25, 25, 49, 73]
    assert saved["cursor"] == 96
    worker._flush_events(root, "/executions/test", saved, True)
    assert saved["cursor"] == 120 and saved["event_offset"] == len(raw.encode())
    assert client.acked == set(range(1, 121)) and pending_events(root / "events.jsonl", saved) == ([], False)
    # Legacy server still receives no batch request and advances per event.
    client.sent.clear()
    legacy = {"cursor": 0}
    worker._flush_events(root, "/executions/test", legacy, False)
    assert legacy["cursor"] == 24 and client.sent == [[i] for i in range(1, 25)]
    # Clock budget expired after first request: cap independent of batch count.
    monkeypatch.setattr(executor, "EVENT_DRAIN_SECONDS", 1)
    monkeypatch.setattr(executor, "time", SimpleNamespace(monotonic=iter([0, 2]).__next__))
    client.sent.clear()
    delayed = {"cursor": 0}
    worker._flush_events(root, "/executions/test", delayed, True)
    assert delayed["cursor"] == 24 and len(client.sent) == 1
