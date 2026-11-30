"""Stage 42-3：Mock 推理后端（21-1 残留）。

mock Worker（MT_WORKER_MOCK_GPU=1，与 42-1 的 mock GPU 同一开关）收到在线
服务任务后不加载真实模型：runner 在 mock 下改走 MockInference，executor 的
prepare 在 mock 服务下同样跳过数据与模型下载；MockInference 走与真实 Qwen
推理同一份 prepare_request/LabelConstraint 校验，返回确定性 mock 标注结果
（标签按输入文本哈希确定、固定置信度 0.99、结果里标 mock），智能标注流程在
mock 下端到端跑通。
"""
import json
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worker/src"))

from training_worker import probe
from training_worker.journal import read_json, write_json
from training_worker.mock_inference import MOCK_CONFIDENCE, MockInference, mock_label
from training_worker.runner import Stopped, run_job

PROFILE = {"mode": "label", "instruction": "Classify the SMS as ham or spam.", "labels": ["ham", "spam"]}


def _spec(tmp_path, kind="service", trainer_id="qwen-lora-v1", profile=PROFILE):
    config = {"seed": 7, "inference": profile}
    return {"execution_id": "exe_mock", "job_id": "job_mock", "kind": kind,
            "snapshot": {"protocol_version": 1, "trainer_id": trainer_id, "task_type": "llm_sft",
                         "config": config},
            "device": {"kind": "cpu", "hardware_id": "cpu:0"},
            "run_dir": str(tmp_path), "event_seq": 0}


class _FakeRuntime:
    """只实现 MockInference 用到的 runtime 接口：check_stop。"""

    def __init__(self, stop=False):
        self.stop = stop

    def check_stop(self):
        if self.stop:
            raise Stopped()


def _mock_on(monkeypatch):
    monkeypatch.setenv(probe.MOCK_GPU_ENV, "1")


def test_mock_label_is_deterministic_and_valid(tmp_path):
    """mock 标注确定性：同一文本永远同一标签，标签必在部署标签内，结果标 mock。"""
    model = MockInference(_spec(tmp_path), _FakeRuntime())
    first = model.predict({"text": "win a prize now", "max_new_tokens": 32})
    assert first == {"text": "ham", "label": "ham", "confidence": MOCK_CONFIDENCE, "mock": True}
    assert model.predict({"text": "win a prize now", "max_new_tokens": 32}) == first
    # 不同文本可分到不同标签（哈希确定性选签，不是永远返回首个标签）。
    assert model.predict({"text": "call me later", "max_new_tokens": 32})["label"] == "spam"
    assert mock_label("win a prize now", ["ham", "spam"]) == "ham"


def test_mock_label_constraint_still_enforced(tmp_path):
    """约束校验仍生效：mock 不放宽 prepare_request/LabelConstraint 的任何校验。"""
    model = MockInference(_spec(tmp_path), _FakeRuntime())
    with pytest.raises(ValueError, match="输出长度"):
        model.predict({"text": "hello", "max_new_tokens": 1})
    with pytest.raises(ValueError, match="输入"):
        model.predict({"text": "x" * 3000, "max_new_tokens": 32})
    duplicate = MockInference(_spec(tmp_path, profile={**PROFILE, "labels": ["ham", "ham"]}), _FakeRuntime())
    with pytest.raises(ValueError):
        duplicate.predict({"text": "hello", "max_new_tokens": 32})
    bad_mode = MockInference(_spec(tmp_path, profile={"mode": "classify", "labels": ["ham", "spam"]}), _FakeRuntime())
    with pytest.raises(ValueError, match="输出模式"):
        bad_mode.predict({"text": "hello", "max_new_tokens": 32})


def test_mock_generate_mode_returns_mock_text(tmp_path):
    """生成模式：无 inference 配置的旧服务仍走生成口径，返回确定性 mock 文本并标 mock。"""
    model = MockInference(_spec(tmp_path, profile=None), _FakeRuntime())
    result = model.predict({"text": "hello world", "max_new_tokens": 20})
    assert result == {"text": "mock 生成：hello world", "mock": True}
    assert model.predict({"text": "hello world", "max_new_tokens": 20}) == result


def _wait_for(path, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            return True
        time.sleep(0.05)
    return False


def test_run_job_mock_service_end_to_end_without_torch(monkeypatch, tmp_path):
    """端到端：mock 下 run_job 起在线服务，全程不导入 torch，调用回传 mock 标注。"""
    _mock_on(monkeypatch)
    assert "torch" not in sys.modules
    write_json(tmp_path / "spec.json", _spec(tmp_path))
    thread = threading.Thread(target=run_job, args=(tmp_path / "spec.json",), daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if (tmp_path / "events.jsonl").exists():
                events = [json.loads(line) for line in (tmp_path / "events.jsonl").read_text(encoding="utf-8").splitlines()]
                if events and events[-1]["type"] == "ready":
                    break
            time.sleep(0.05)
        else:
            raise AssertionError("在线服务未在 10 秒内就绪")
        assert events[0]["type"] == "started"
        calls = tmp_path / "calls"
        calls.mkdir(exist_ok=True)
        write_json(calls / "cal_1.json", {"text": "win a prize now", "max_new_tokens": 32})
        assert _wait_for(calls / "cal_1.result.json")
        call_result = read_json(calls / "cal_1.result.json")
        assert call_result == {"status": "succeeded",
                               "result": {"text": "ham", "label": "ham", "confidence": MOCK_CONFIDENCE, "mock": True}}
        assert "torch" not in sys.modules  # mock 推理全程未碰 torch。
    finally:
        (tmp_path / "cancel.json").write_text("{}", encoding="utf-8")
        thread.join(timeout=10)
    assert not thread.is_alive()
    assert read_json(tmp_path / "result.json") == {"status": "stopped", "result": {}}


def test_mock_off_service_does_not_simulate(monkeypatch, tmp_path):
    """mock 关闭时不模拟：无 torch 的机器上真实推理路径失败，不产生 mock 调用结果。"""
    monkeypatch.delenv(probe.MOCK_GPU_ENV, raising=False)
    write_json(tmp_path / "spec.json", _spec(tmp_path))
    run_job(tmp_path / "spec.json")
    result = read_json(tmp_path / "result.json")
    assert result["status"] == "failed" and result["result"]["failure_code"] == "RUNTIME_ERROR"
    assert not (tmp_path / "calls").exists()


def test_mock_shaped_result_accepted_by_platform(app, admin, workspace):
    """平台侧：mock 形态的结果（含 confidence/mock 附加键）按部署标签约束正常落库。"""
    import secrets
    from fastapi.testclient import TestClient
    from conftest import create_group
    from test_compute import enrollment, registration
    from test_inference_contract import available_qwen
    base, version, _ = available_qwen(app, admin, workspace)
    group = create_group(admin)
    actor = admin.get("/api/v1/auth/session").json()["data"]["user"]
    assert admin.patch(f"/api/v1/admin/users/{actor['id']}", headers={"If-Match": str(actor["revision"])}, json={"group_id": group["id"]}).status_code == 200
    profile = {"mode": "label", "instruction": "Classify.", "labels": ["ham", "spam"]}
    draft = admin.post(base + "/jobs", json={"name": "mock 标注服务", "kind": "service", "model_version_id": version, "device_kind": "cuda", "config": {"inference": profile}}).json()["data"]
    assert admin.post(base + f"/jobs/{draft['id']}/submit", headers={"If-Match": str(draft["revision"])}).status_code == 200
    _, code = enrollment(admin, workspace); key = secrets.token_urlsafe(32)
    payload = registration(code, key); payload["inventory"]["runtime"]["trainers"] = ["qwen-lora-v1"]
    with TestClient(app) as worker:
        assert worker.post("/api/worker/v1/register", json=payload).status_code == 200
        worker.headers["Authorization"] = "Bearer " + key
        payload["inventory"]["runtime"]["inference_contract_version"] = 1
        assert worker.post("/api/worker/v1/inventory", json={"request_id": "startup", "inventory": payload["inventory"]}).status_code == 200
        assignment = worker.post("/api/worker/v1/claim", json={}).json()["data"]
        assert assignment and assignment["job_id"] == draft["id"]
        eid = assignment["execution_id"]
        assert worker.post(f"/api/worker/v1/executions/{eid}/events", json={"seq": 1, "type": "ready", "payload": {}}).status_code == 200
        call = admin.post(base + f"/jobs/{draft['id']}/calls", json={"text": "call me later"}).json()["data"]
        mock_result = {"status": "succeeded", "result": {"text": "spam", "label": "spam", "confidence": MOCK_CONFIDENCE, "mock": True}}
        assert worker.post(f"/api/worker/v1/executions/{eid}/calls/{call['id']}", json=mock_result).status_code == 200
        stored = admin.get(base + f"/calls/{call['id']}").json()["data"]
        assert stored["status"] == "succeeded" and stored["result"] == mock_result["result"]


def test_executor_prepare_skips_downloads_for_mock_service(monkeypatch, tmp_path):
    """executor：mock 在线服务跳过数据与模型下载（mock 推理不加载权重）。"""
    from training_worker import executor as module
    _mock_on(monkeypatch)

    def no_download(*args, **kwargs):
        raise AssertionError("mock 服务不应下载输入文件")

    monkeypatch.setattr(module, "download", no_download)

    class _Process:
        pid = 12345

        def poll(self):
            return None

    monkeypatch.setattr(module.subprocess, "Popen", lambda *args, **kwargs: _Process())
    agent = SimpleNamespace(root=tmp_path, client=SimpleNamespace(),
                            args=SimpleNamespace(trainer_python=sys.executable, bundle="bundle"))
    executor = module.Executor(agent)
    path = tmp_path / "executions" / "exe_mock"
    journal = {"assignment": {"execution_id": "exe_mock", "kind": "service", "redelivered": False,
                              "snapshot": {"dataset_sha256": "abc", "model_sha256": "def"},
                              "device": {"kind": "cpu", "hardware_id": "cpu:0"}},
               "cursor": 0, "pid": None, "phase": "preparing"}
    executor.prepare(path, journal)
    spec = read_json(path / "spec.json")
    assert spec["dataset_path"] is None and spec["model_path"] is None
    assert read_json(path / "journal.json")["phase"] == "running"
