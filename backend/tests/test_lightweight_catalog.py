"""Public training surfaces and real isolated CPU model checkpoints."""
import base64
from dataclasses import replace
import io
import json
import math
import secrets
from threading import Thread
from time import monotonic, sleep
import zipfile

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
import pytest

from conftest import create_group
from model_platform.services.assets import SMOLLM2_REPO, SMOLLM2_REVISION
from test_compute import enrollment, registration
from test_jobs import submit

TRAINERS = {
    "text_classification": "text-cnn-v1",
    "image_classification": "image-depthwise-v1",
    "llm_sft": "smollm2-lora-v1",
}


def prepare(app, admin, workspace, task):
    app.state.settings = replace(app.state.settings, max_upload_bytes=262144, max_samples=100)
    base = f"/api/v1/workspaces/{workspace}"
    me = admin.get("/api/v1/auth/session").json()["data"]["user"]
    group = create_group(admin, name="轻量模型验收")
    r = admin.patch(f"/api/v1/admin/users/{me['id']}", headers={"If-Match": str(me["revision"])},
                    json={"group_id": group["id"]})
    assert r.status_code == 200, r.text
    request = {"task_types": [task], "lightweight_only": True}
    first = admin.post(base + "/presets", json=request)
    assert first.status_code == 200, first.text
    assert first.json()["data"] == admin.post(base + "/presets", json=request).json()["data"]
    opts = admin.get(base + "/job-options").json()["data"]
    model = next(item for item in opts["models"] if item["trainer_id"] == TRAINERS[task])
    assert model["trainable"] is True and model["task_type"] == task
    dataset = next(item for item in opts["datasets"] if item["task_type"] == task)
    return base, model, dataset


def put_data(admin, base, task, filename, raw):
    r = admin.post(base + "/dataset-imports", data={"name": "独立验收样本", "task_type": task},
                   files={"file": (filename, raw)})
    assert r.status_code == 201, r.text
    return r.json()["data"]["version"]["id"]


def worker_for(app, admin, workspace, trainer):
    _, code = enrollment(admin, workspace)
    key = secrets.token_urlsafe(32)
    payload = registration(code, key)
    payload["inventory"]["runtime"].update(trainers=[trainer], inference_contract_version=1)
    worker = TestClient(app)
    r = worker.post("/api/worker/v1/register", json=payload)
    assert r.status_code == 200, r.text
    worker.headers["Authorization"] = "Bearer " + key
    worker.test_heartbeat_seq = r.json()["data"]["next_seq"]
    return worker


def worker_run(worker, tmp_path, job, *, service=False):
    from training_worker.runner import run_job

    heartbeat = worker.post("/api/worker/v1/heartbeat", json={"protocol_version": 1, "seq": worker.test_heartbeat_seq})
    assert heartbeat.status_code == 200, heartbeat.text
    worker.test_heartbeat_seq += 1
    claim = worker.post("/api/worker/v1/claim", json={})
    assert claim.status_code == 200, claim.text
    lease = claim.json()["data"]
    assert lease["job_id"] == job["id"] and lease["device"]["kind"] == "cpu", lease
    assert lease["snapshot"] == job["snapshot"]
    endpoint = f"/api/worker/v1/executions/{lease['execution_id']}"
    root = tmp_path / job["id"]
    root.mkdir()
    spec = {**lease, "run_dir": str(root), "snapshot": lease["snapshot"]}
    if job["kind"] == "train":
        control = worker.get(endpoint + "/control")
        assert control.status_code == 200
        spec["telemetry_batch"] = control.json()["data"]["telemetry_batch"]
        assert spec["telemetry_batch"] == 1
    for resource, field, filename in (("input", "dataset_path", "input"), ("model", "model_path", "model.zip")):
        reply = worker.get(f"{endpoint}/{resource}")
        if reply.status_code == 200:
            target = root / filename
            target.write_bytes(reply.content)
            spec[field] = str(target)
        else:
            assert reply.status_code == 404, reply.text
    path = root / "spec.json"
    path.write_text(json.dumps(spec))
    thread = None
    if service:
        thread = Thread(target=run_job, args=(path,), daemon=True)
        thread.start()
        wait_until(lambda: (root / "result.json").exists() or
                   ((root / "events.jsonl").exists() and '"ready"' in (root / "events.jsonl").read_text()))
    else:
        run_job(path)
    for line in (root / "events.jsonl").read_text().splitlines():
        response = worker.post(endpoint + "/events", json=json.loads(line))
        assert response.status_code == 200, response.text
    if not service:
        result = json.loads((root / "result.json").read_text())
        assert result["status"] == "succeeded", result
        if job["kind"] == "train":
            events = [json.loads(line) for line in (root / "events.jsonl").read_text().splitlines()]
            tensors = [tensor for event in events if event["type"] == "distribution" for tensor in event["payload"]["tensors"]]
            assert {tensor["kind"] for tensor in tensors} == {"weight", "gradient"}
            if job["snapshot"]["trainer_id"] == "smollm2-lora-v1":
                assert all("lora_A" in tensor["name"].split(".") or "lora_B" in tensor["name"].split(".") for tensor in tensors)
            response = worker.post(endpoint + "/artifact", files={"file": ("artifact.zip", (root / "artifact.zip").read_bytes())})
            assert response.status_code == 200, response.text
        response = worker.post(endpoint + "/finish", json=result)
        assert response.status_code == 200, response.text
    else:
        assert not (root / "result.json").exists(), (root / "result.json").read_text() if (root / "result.json").exists() else ""
    return root, endpoint, thread


def wait_until(condition, duration=25):
    stop = monotonic() + duration
    while monotonic() < stop:
        if condition():
            return
        sleep(.03)
    raise AssertionError("Worker did not report within the local test window")


def run_service(admin, worker, base, tmp_path, model_id, input_payload, inference=None):
    cfg = {"inference": inference} if inference else {}
    service = submit(admin, base, {"name": "本地隔离推理", "kind": "service", "model_version_id": model_id, "config": cfg})
    root, endpoint, thread = worker_run(worker, tmp_path, service, service=True)
    try:
        path = f"{base}/jobs/{service['id']}/calls"
        response = admin.post(path, json=input_payload)
        assert response.status_code == 202, response.text
        call_id = response.json()["data"]["id"]
        from training_worker.journal import write_json
        claim = worker.get(endpoint + "/control")
        assert claim.status_code == 200, claim.text
        result_row = next(item for item in claim.json()["data"]["calls"] if item["id"] == call_id)
        request = root / "calls" / (call_id + ".json")
        write_json(request, result_row["input"])
        reply = request.with_suffix(".result.json")
        wait_until(reply.exists)
        result = json.loads(reply.read_text())
        assert result["status"] == "succeeded", result
        receipt = worker.post(endpoint + "/calls/" + call_id, json=result)
        assert receipt.status_code == 200, receipt.text
        row = admin.get(base + "/calls/" + call_id)
        assert row.status_code == 200 and row.json()["data"]["result"] == result["result"]
        return result["result"]
    finally:
        (root / "cancel.json").write_text("{}")
        thread.join(5)
        assert not thread.is_alive()


def test_lightweight_catalog_legacy_devices_and_scoped_presets(app, admin, workspace):
    base, model, data = prepare(app, admin, workspace, "llm_sft")
    templates = admin.get("/api/v1/trainer-templates").json()["data"]
    assert {row["id"] for row in templates if row["task_type"] == "llm_sft"} == {"qwen-lora-v1", "smollm2-lora-v1"}
    assert model["source_ref"] == SMOLLM2_REPO
    job = submit(admin, base, {"name": "CPU LoRA", "model_version_id": model["id"], "dataset_version_id": data["id"]})
    assert job["snapshot"]["smollm2_revision"] == SMOLLM2_REVISION
    with worker_for(app, admin, workspace, "text-classifier-v1") as legacy:
        r = legacy.post("/api/worker/v1/claim", json={})
        assert r.status_code == 200 and r.json()["data"] is None, r.text
    assert admin.post(base + "/presets", json={"task_types": ["llm_sft"]}).status_code == 200
    options = admin.get(base + "/job-options").json()["data"]
    qwen = next(m for m in options["models"] if m["trainer_id"] == "qwen-lora-v1")
    no_gpu = admin.post(base + "/jobs", json={"name": "Qwen 仍需 CUDA", "model_version_id": qwen["id"], "dataset_version_id": data["id"]})
    assert no_gpu.status_code == 422 and no_gpu.json()["error"]["code"] == "GPU_REQUIRED"
    other = admin.post("/api/v1/workspaces", json={"name": "另一个空间"}).json()["data"]["id"]
    wrong = admin.post(f"/api/v1/workspaces/{other}/jobs", json={"name": "跨空间", "model_version_id": model["id"], "dataset_version_id": data["id"]})
    assert wrong.status_code == 422 and wrong.json()["error"]["code"] == "INVALID_MODEL"


@pytest.mark.parametrize("task", ["text_classification", "image_classification"])
def test_real_lightweight_cpu_classification(app, admin, workspace, tmp_path, task):
    pytest.importorskip("torch")
    pytest.importorskip("safetensors")
    base, model, data = prepare(app, admin, workspace, task)
    if task == "text_classification":
        independent = put_data(admin, base, task, "independent.csv", (
            "text,label\n清楚好用,正向\n方便快捷,正向\n很慢,负向\n使用困难,负向\n"
        ).encode())
        args = {"text": "清楚快捷"}
    else:
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as z:
            rows = ["filename,label"]
            for label in ("圆形", "方形"):
                for i in (0, 1):
                    image = Image.new("RGB", (32, 32), (245, 244, 243))
                    draw = ImageDraw.Draw(image)
                    (draw.ellipse if label == "圆形" else draw.rectangle)((5 + i, 8, 29, 24), fill="black")
                    sample = io.BytesIO()
                    image.save(sample, format="PNG")
                    name = f"images/{len(rows)}.png"
                    rows.append(f"{name},{label}")
                    z.writestr(name, sample.getvalue())
            z.writestr("labels.csv", "\n".join(rows))
        independent = put_data(admin, base, task, "independent.zip", stream.getvalue())
        args = {"image_base64": base64.b64encode(sample.getvalue()).decode()}
    train = submit(admin, base, {"name": "从零训练分类", "model_version_id": model["id"], "dataset_version_id": data["id"],
                                 "config": {"epochs": 2, "batch_size": 4, "learning_rate": .01}})
    with worker_for(app, admin, workspace, TRAINERS[task]) as worker:
        root, _, _ = worker_run(worker, tmp_path, train)
        output = admin.get(f"{base}/jobs/{train['id']}").json()["data"]["output_model_version_id"]
        assert output and (root / "artifact.zip").stat().st_size < 256 * 1024
        evaluation = submit(admin, base, {"name": "独立分类评估", "kind": "evaluate",
                                          "model_version_id": output, "dataset_version_id": independent})
        worker_run(worker, tmp_path, evaluation)
        assert admin.get(f"{base}/jobs/{evaluation['id']}").json()["data"]["status"] == "succeeded"
        result = run_service(admin, worker, base, tmp_path, output, args)
        assert result["label"] in result["scores"] and sum(result["scores"].values()) == pytest.approx(1.0)


def test_offline_public_smollm2_real_cpu_reuses_adapter(app, admin, workspace, tmp_path, monkeypatch):
    pytest.importorskip("torch")
    pytest.importorskip("peft")
    from training_worker.pretrained import SMOLLM2
    from safetensors.torch import load

    if not SMOLLM2.ready():
        pytest.skip("Optional official SmolLM2 snapshot is not cached on this worker")
    from training_worker.trainer_registry import supported_trainers
    with monkeypatch.context() as isolated:
        isolated.setenv("HF_HOME", str(tmp_path / "uncached"))
        assert SMOLLM2.trainer not in supported_trainers()
    assert SMOLLM2.trainer in supported_trainers()
    base, model, data = prepare(app, admin, workspace, "llm_sft")
    config = {"epochs": 1, "batch_size": 2, "max_length": 32, "learning_rate": .002, "lora_rank": 4}
    held_out = put_data(admin, base, "llm_sft", "held-out.jsonl", "\n".join(
        json.dumps({"instruction": "Classify the feedback. Answer positive or negative only.", "input": text, "output": label})
        for text, label in (("Helpful interface", "positive"), ("Poor error handling", "negative"))
    ).encode())

    train = submit(admin, base, {"name": "CPU 首次微调", "model_version_id": model["id"],
                                 "dataset_version_id": data["id"], "config": config})
    with worker_for(app, admin, workspace, SMOLLM2.trainer) as worker:
        first, _, _ = worker_run(worker, tmp_path, train)
        fitted = admin.get(f"{base}/jobs/{train['id']}").json()["data"]
        assert fitted["result"]["response_tokens"] > 0 and math.isfinite(fitted["result"]["perplexity"])
        view = admin.get(base + "/job-options").json()["data"]["models"]
        assert next(row for row in view if row["id"] == fitted["output_model_version_id"])["adapter_rank"] == 4
        wrong = admin.post(base + "/jobs", json={"name": "不支持更换已训练 Adapter 的 rank",
                           "model_version_id": fitted["output_model_version_id"], "dataset_version_id": data["id"],
                           "config": {**config, "lora_rank": 8}}).json()["data"]
        incompatible = admin.post(f"{base}/jobs/{wrong['id']}/submit", headers={"If-Match": str(wrong["revision"])})
        assert incompatible.status_code == 422 and incompatible.json()["error"]["code"] == "ADAPTER_RANK_MISMATCH"
        continuation = submit(admin, base, {"name": "同基座二次微调", "model_version_id": fitted["output_model_version_id"],
                                             "dataset_version_id": data["id"], "config": config})
        second, _, _ = worker_run(worker, tmp_path, continuation)
        with zipfile.ZipFile(first / "artifact.zip") as a, zipfile.ZipFile(second / "artifact.zip") as b:
            a_weights, b_weights = [load(z.read("adapter_model.safetensors")) for z in (a, b)]
            assert sum(tensor.numel() for tensor in a_weights.values()) == 230400
            assert a_weights.keys() == b_weights.keys() and any(not (a_weights[k] == b_weights[k]).all() for k in a_weights)
            assert json.loads(b.read("adapter_config.json"))["base_model_name_or_path"] == SMOLLM2_REPO
        artifact = admin.get(f"{base}/jobs/{continuation['id']}").json()["data"]["output_model_version_id"]
        evaluation = submit(admin, base, {"name": "独立 LoRA 评估", "kind": "evaluate",
                                          "model_version_id": artifact, "dataset_version_id": held_out, "config": config})
        worker_run(worker, tmp_path, evaluation)
        assert admin.get(f"{base}/jobs/{evaluation['id']}").json()["data"]["result"]["samples"] == 2
        inferred = run_service(admin, worker, base, tmp_path, artifact, {"text": "The UI is helpful"}, {
            "mode": "label", "labels": ["negative", "positive"],
            "instruction": "Classify the feedback. Answer positive or negative only.",
        })
        assert inferred["label"] in {"positive", "negative"}
