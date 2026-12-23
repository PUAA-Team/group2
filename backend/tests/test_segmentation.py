"""Real CPU integration uses the fixture service, not production data."""
import base64
from dataclasses import replace
import io
import json
import secrets
from threading import Thread
from time import monotonic, sleep
import zipfile

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
import pytest

from model_platform.errors import Problem
from model_platform.services.dataset_files import parse_samples
from model_platform.services.presets import preset_content
from test_compute import enrollment, registration
from test_jobs import submit
from test_training_websocket import ORIGIN, monitor
from conftest import create_group


def packaged(offset=0, *, bad=None):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        lines = ["filename,mask"]
        for index in range(6):
            rgb = Image.new("RGB", (64, 64), (40 + offset + index, 75, 100))
            mask = Image.new("L", (64, 64))
            rect = (10 + index, 14, 47, 48)
            ImageDraw.Draw(rgb).rectangle(rect, fill=(234, 184, 100))
            ImageDraw.Draw(mask).rectangle(rect, fill=2 if bad == "value" else 1)
            if bad == "size":
                mask = mask.resize((32, 32))
            for filename, item in [(f"i/{index}.png", rgb), (f"m/{index}.png", mask)]:
                image = io.BytesIO(); item.save(image, format="PNG")
                archive.writestr(filename, image.getvalue())
            lines.append(f"i/{index}.png,m/{index}.png" if bad != "path" else f"i/{index}.png,missing.png")
        archive.writestr("pairs.csv", "\n".join(lines))
    return stream.getvalue()


@pytest.mark.parametrize("bad", ["value", "size", "path"])
def test_segmentation_rejects_bad_pair_and_mask(bad):
    with pytest.raises(Problem) as invalid:
        parse_samples(packaged(bad=bad), "image_segmentation", "pairs.zip", 300)
    assert invalid.value.code == "INVALID_SEGMENTATION_DATASET"


def create_assets(app, admin, workspace):
    app.state.settings = replace(app.state.settings, max_upload_bytes=262144, max_samples=1000)
    base = f"/api/v1/workspaces/{workspace}"
    me = admin.get("/api/v1/auth/session").json()["data"]["user"]
    allowed = create_group(admin, name="分割研发组")
    r = admin.patch(f"/api/v1/admin/users/{me['id']}", json={"group_id": allowed["id"]},
                    headers={"If-Match": str(me["revision"])})
    assert r.status_code == 200, r.text
    presets = admin.post(base + "/presets", json={"task_types": ["image_segmentation"]})
    assert presets.status_code == 200, presets.text
    return base


def import_pair(admin, base, name, data):
    imported = admin.post(base + "/dataset-imports", data={"name": name, "task_type": "image_segmentation"},
                          files={"file": ("pairs.zip", data, "application/zip")})
    assert imported.status_code == 201, imported.text
    return imported.json()["data"]["version"]["id"]


def test_segmentation_dataset_asset_and_preview(app, admin, workspace):
    base = create_assets(app, admin, workspace)
    zip_name, data = preset_content("image_segmentation")
    rows, meta = parse_samples(data, "image_segmentation", zip_name, 100)
    assert len(rows) == meta["sample_count"] == 24 and meta["status"] == "available"
    data_id = import_pair(admin, base, "样本", packaged())
    res = admin.get(f"{base}/dataset-versions/{data_id}/segmentation/0/mask")
    assert res.status_code == 200 and "no-store" in res.headers["cache-control"] and res.content.startswith(b"\x89PNG")
    assert set(Image.open(io.BytesIO(res.content)).tobytes()) == {0, 255}
    assert admin.get(f"{base}/dataset-versions/{data_id}/segmentation/10/mask").status_code == 404
    with TestClient(app) as anonymous:
        assert anonymous.get(f"{base}/dataset-versions/{data_id}/segmentation/0/mask").status_code == 401
    opts = admin.get(base + "/job-options").json()["data"]
    assert "image_segmentation" in opts["allowed_training_types"]
    assert "image-unet-v1" in {item["trainer_id"] for item in opts["models"]}


def wait_for(predicate, seconds=15):
    until = monotonic() + seconds
    while monotonic() < until:
        if predicate():
            return
        sleep(.05)
    raise AssertionError("Worker did not produce expected local file")


@pytest.mark.parametrize("telemetry", [False, True], ids=["legacy-worker", "negotiated-telemetry"])
def test_real_cpu_segmentation_train_evaluate_invoke(app, admin, workspace, tmp_path, telemetry):
    pytest.importorskip("torch")
    pytest.importorskip("safetensors")
    import torch
    from training_worker.runner import run_job
    from training_worker.segmentation import segmentation_scores
    assert segmentation_scores([[6, 2], [1, 3]])["foreground_dice"] == pytest.approx(2 / 3)
    base = create_assets(app, admin, workspace)
    train_data = import_pair(admin, base, "合成训练", packaged(0))
    eval_data = import_pair(admin, base, "独立合成测试", packaged(25))
    same_pixels = import_pair(admin, base, "同训练包重复上传", packaged(0))
    model = admin.get(base + "/job-options").json()["data"]["models"][0]["id"]
    train = submit(admin, base, {"name": "真 CPU 分割", "model_version_id": model, "dataset_version_id": train_data,
                                "config": {"batch_size": 2, "epochs": 9, "learning_rate": .01}})
    _, code = enrollment(admin, workspace)
    key = secrets.token_urlsafe(32)
    inventory = registration(code, key)
    inventory["inventory"]["runtime"].update(torch_version=torch.__version__, trainers=["image-unet-v1"])
    with TestClient(app) as client:
        reg = client.post("/api/worker/v1/register", json=inventory)
        assert reg.status_code == 200, reg.text
        client.headers["Authorization"] = "Bearer " + key

        def launch(job, background=False):
            claimed = client.post("/api/worker/v1/claim", json={}).json()["data"]
            assert claimed["job_id"] == job["id"], claimed
            path = f"/api/worker/v1/executions/{claimed['execution_id']}"
            root = tmp_path / job["id"]; root.mkdir()
            snapshot = {"run_dir": str(root), "device": {"kind": "cpu"}, "snapshot": job["snapshot"], "kind": job["kind"]}
            if telemetry and job["kind"] == "train":
                snapshot["telemetry_batch"] = client.get(path + "/control").json()["data"]["telemetry_batch"]
                assert snapshot["telemetry_batch"] == 1
            for endpoint, field, filename in [("input", "dataset_path", "data.zip"), ("model", "model_path", "model.zip")]:
                reply = client.get(f"{path}/{endpoint}")
                if reply.status_code == 200:
                    target = root / filename; target.write_bytes(reply.content); snapshot[field] = str(target)
                else:
                    assert reply.status_code == 404, reply.text
            spec = root / "spec.json"; spec.write_text(json.dumps(snapshot))
            if background:
                thread = Thread(target=run_job, args=(spec,), daemon=True); thread.start()
            else:
                run_job(spec)
                thread = None
            wait_for(lambda: (root / "events.jsonl").exists() and ("ready" in (root / "events.jsonl").read_text() if background else True))
            events = [json.loads(line) for line in (root / "events.jsonl").read_text().splitlines()]
            if telemetry and job["kind"] == "train":
                for index in range(0, len(events), 16):
                    rows = events[index:index + 16]
                    for _ in range(2):
                        receipt = client.post(path + "/events/batch", json={"events": rows})
                        assert receipt.status_code == 200, receipt.text
                        assert receipt.json()["data"]["next_seq"] == rows[-1]["seq"] + 1
            else:
                for event in events:
                    receipt = client.post(path + "/events", json=event)
                    assert receipt.status_code == 200, receipt.text
            if not background:
                if job["kind"] == "train":
                    response = client.post(path + "/artifact", files={"file": ("artifact.zip", (root / "artifact.zip").read_bytes())})
                    assert response.status_code == 200, response.text
                result = json.loads((root / "result.json").read_text())
                assert result["status"] == "succeeded", result
                response = client.post(path + "/finish", json=result)
                assert response.status_code == 200, response.text
            return root, path, thread

        train_root, _, _ = launch(train)
        trained = admin.get(f"{base}/jobs/{train['id']}").json()["data"]
        trained_model = trained["output_model_version_id"]
        assert trained_model and trained["result"]["validation_samples"] == 1
        metrics = [json.loads(line)["payload"] for line in (train_root / "events.jsonl").read_text().splitlines()
                   if json.loads(line)["type"] == "metric"]
        assert len(metrics) == 9 and metrics[-1]["loss"] != metrics[0]["loss"]
        assert all("val_mean_iou" in point and "val_foreground_dice" in point for point in metrics)
        url = f"{base}/jobs/{train['id']}"
        exported = admin.get(url + "/tensorboard")
        assert exported.status_code == 200
        assert b"iou/mean_validation" in exported.content and b"dice/foreground_validation" in exported.content
        rows = admin.get(url + "/events").json()["data"]
        distributions = [row for row in rows if row["type"] == "distribution"]
        if telemetry:
            assert [(row["payload"]["epoch"], row["payload"]["step"]) for row in distributions] == [
                (metric["epoch"], metric["step"]) for metric in metrics]
            assert all(0 < len(row["payload"]["tensors"]) <= 8 for row in distributions)
            first, last = distributions[0]["payload"]["tensors"], distributions[-1]["payload"]["tensors"]
            assert {entry["kind"] for entry in first} == {"weight", "gradient"}
            name = "enc1.0.weight"
            def conv(tensors):
                return next(entry for entry in tensors if entry["kind"] == "weight" and entry["name"] == name)
            assert conv(first)["p50"] != conv(last)["p50"]
            assert b"parameters/weight/enc1.0.weight" in exported.content
            assert b"parameters/gradient/enc1.0.weight" in exported.content
            try:
                from tensorboard.backend.event_processing.event_accumulator import EventAccumulator
            except ImportError:
                pass  # The release backend need not install TensorBoard.
            else:
                target = tmp_path / "events.out.tfevents.segmentation"
                target.write_bytes(exported.content)
                report = EventAccumulator(str(target), size_guidance={"histograms": 0}).Reload()
                steps = [point["step"] for point in metrics]
                for tag in ("iou/mean_validation", "dice/foreground_validation"):
                    assert [point.step for point in report.Scalars(tag)] == steps
                for kind in ("weight", "gradient"):
                    assert [point.step for point in report.Histograms(f"parameters/{kind}/{name}")] == steps
            after = distributions[0]["seq"] - 1
            with admin.websocket_connect(monitor(workspace, train["id"], after), headers=ORIGIN) as stream:
                frame = stream.receive_json()
                assert frame["status"] == "succeeded"
                assert frame["events"] == [row for row in rows if row["seq"] > after]
                assert {row["execution_id"] for row in frame["events"]} == {distributions[0]["execution_id"]}
                assert len({row["seq"] for row in frame["events"]}) == len(frame["events"])
        else:
            assert not distributions and b"parameters/" not in exported.content
        rejected = admin.post(base + "/jobs", json={"name": "训练图泄漏", "kind": "evaluate",
                                                    "model_version_id": trained_model, "dataset_version_id": same_pixels}).json()["data"]
        repeat = admin.post(f"{base}/jobs/{rejected['id']}/submit", headers={"If-Match": str(rejected["revision"])})
        assert repeat.status_code == 422 and repeat.json()["error"]["code"] == "EVALUATION_DATA_OVERLAP", repeat.text
        evaluation = submit(admin, base, {"name": "独立合成评估", "kind": "evaluate",
                                         "model_version_id": trained_model, "dataset_version_id": eval_data})
        evaluation_root, _, _ = launch(evaluation)
        assert all(json.loads(line)["type"] != "distribution"
                   for line in (evaluation_root / "events.jsonl").read_text().splitlines())
        assessed = admin.get(f"{base}/jobs/{evaluation['id']}").json()["data"]["result"]
        assert assessed["samples"] == 6 and assessed["valid_pixels"] == 6 * 128 * 128
        assert 0 < assessed["foreground_dice"] <= 1 and "segmentation_examples" not in assessed
        preview_response = admin.get(f"{base}/jobs/{evaluation['id']}/segmentation-examples")
        assert preview_response.status_code == 200, preview_response.text
        examples = preview_response.json()["data"]
        assert len(examples) == 3
        assert Image.open(io.BytesIO(base64.b64decode(examples[0]["mask_png"]))).size == (128, 128)
        service = submit(admin, base, {"name": "测试内部分割", "kind": "service", "model_version_id": trained_model})
        service_root, worker_service, process = launch(service, background=True)
        try:
            raw = admin.get(f"{base}/dataset-versions/{eval_data}/segmentation/0/image").content
            reply = admin.post(f"{base}/jobs/{service['id']}/calls", json={"image_base64": base64.b64encode(raw).decode()})
            assert reply.status_code == 202, reply.text
            call_id = reply.json()["data"]["id"]
            control = client.get(worker_service + "/control").json()["data"]
            call = next(item for item in control["calls"] if item["id"] == call_id)
            target = service_root / "calls" / f"{call_id}.json"
            target.write_text(json.dumps(call["input"]))
            reply_file = target.with_suffix(".result.json")
            wait_for(reply_file.exists)
            receipt = client.post(worker_service + f"/calls/{call_id}", json=json.loads(reply_file.read_text()))
            assert receipt.status_code == 200, receipt.text
            prediction = admin.get(f"{base}/calls/{call_id}").json()["data"]
            assert prediction["status"] == "succeeded" and 0 < prediction["result"]["foreground_ratio"] < 1
            assert Image.open(io.BytesIO(base64.b64decode(prediction["result"]["mask_png"]))).size == (128, 128)
            print(f"synthetic real CPU validation loss {metrics[0]['val_loss']:.4f}→{metrics[-1]['val_loss']:.4f}; independent mIoU {assessed['mean_iou']:.4f}, Dice {assessed['foreground_dice']:.4f}")
        finally:
            (service_root / "cancel.json").write_text("{}")
            process.join(5)
