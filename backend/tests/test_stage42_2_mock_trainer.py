"""Stage 42-2：Mock 训练执行器（21-1 残留）。

mock Worker（MT_WORKER_MOCK_GPU=1，与 42-1 的 mock GPU 同一开关）收到训练/
评估任务后不跑真实训练：trainer_registry 上报模拟的三个训练器、runner 在
mock 下改走 MockTrainer（不导入 torch）、executor 的 prepare 跳过数据与模型
下载；MockTrainer 按预设曲线逐 epoch 发 metric 事件、写 mock 产物、结果标
mock。取消与超长截断口径与真训练器一致：每轮先 check_stop()，取消一到即
在轮次边界停下，结果为 stopped。
"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worker/src"))

from training_worker import probe, trainer_registry
from training_worker.executor import Executor
from training_worker.journal import read_json, write_json
from training_worker.mock_trainer import MockTrainer, mock_curve
from training_worker.runner import Stopped, run_job

from model_platform.services.artifact_files import validate_artifact


def _spec(tmp_path, epochs=3, trainer_id="text-classifier-v1", kind="train", seed=7):
    return {"execution_id": "exe_mock", "job_id": "job_mock", "kind": kind,
            "snapshot": {"protocol_version": 1, "trainer_id": trainer_id, "task_type": "text_classification",
                         "config": {"epochs": epochs, "seed": seed, "batch_size": 8,
                                    "learning_rate": 0.01, "validation_ratio": 0.2}},
            "device": {"kind": "cpu", "hardware_id": "cpu:0"},
            "run_dir": str(tmp_path), "event_seq": 0}


class _FakeRuntime:
    """只实现 MockTrainer 用到的 runtime 接口：emit/log/check_stop/root/device。"""

    def __init__(self, tmp_path, stop_after=None):
        self.root, self.device = tmp_path, "cpu"
        self.sequence = 0
        self.events, self.logs = [], []
        self.checks = 0
        self.stop_after = stop_after

    def emit(self, kind, payload):
        self.sequence += 1
        self.events.append({"seq": self.sequence, "type": kind, "payload": payload})

    def log(self, text):
        self.logs.append(text)

    def check_stop(self):
        self.checks += 1
        if self.stop_after is not None and self.checks >= self.stop_after:
            raise Stopped()


def _mock_on(monkeypatch):
    monkeypatch.setenv(probe.MOCK_GPU_ENV, "1")


def test_mock_train_event_sequence(tmp_path):
    """mock 任务事件序列：3 轮 metric 事件形状与真训练器一致、曲线单调、确定性可复现。"""
    spec = _spec(tmp_path)
    runtime = _FakeRuntime(tmp_path)
    result = MockTrainer(spec, runtime).train()
    metrics = [event for event in runtime.events if event["type"] == "metric"]
    assert len(metrics) == 3
    assert [event["payload"]["epoch"] for event in metrics] == [1, 2, 3]
    # 事件形状与 Classifier.train 的 metric 事件逐字段一致，前端无需改动。
    assert set(metrics[0]["payload"]) == {"epoch", "step", "loss", "accuracy", "val_loss", "val_accuracy"}
    losses = [event["payload"]["loss"] for event in metrics]
    accuracies = [event["payload"]["accuracy"] for event in metrics]
    assert losses == sorted(losses, reverse=True) and len(set(losses)) == 3
    assert accuracies == sorted(accuracies) and len(set(accuracies)) == 3
    # 同一 seed 下曲线确定性可复现。
    again = _FakeRuntime(tmp_path)
    MockTrainer(spec, again).train()
    assert [event["payload"] for event in again.events] == [event["payload"] for event in runtime.events]
    assert mock_curve(1, 3, 7) == mock_curve(1, 3, 7)
    # 结果键与 Classifier.train 一致，并标 mock；产物过后端结构校验。
    assert result["mock"] is True and result["device"] == "cpu"
    assert result["accuracy"] == accuracies[-1] and result["validation_loss"] == metrics[-1]["payload"]["val_loss"]
    # 49-3：样本数不再全 0（seed 7、无 inference 标签时训练 502、验证 125，
    # 与 mock_sample_counts 的确定性推导一致）；无标签时标签与矩阵仍为空。
    assert result["validation_samples"] == 125 and result["training_samples"] == 502
    assert result["samples"] == 125 and result["labels"] == [] and result["confusion_matrix"] == []
    assert set(result) == {"accuracy", "macro_f1", "labels", "confusion_matrix", "samples",
                           "validation_samples", "training_samples", "device", "validation_loss", "mock"}
    assert len(validate_artifact((tmp_path / "artifact.zip").read_bytes(), "text-classifier-v1")) == 64


def test_mock_train_cancel_before_start(monkeypatch, tmp_path):
    """取消：取消文件已存在时 run_job 在训练循环前即停，不发 metric 事件。"""
    _mock_on(monkeypatch)
    write_json(tmp_path / "spec.json", _spec(tmp_path))
    (tmp_path / "cancel.json").write_text("{}", encoding="utf-8")
    run_job(tmp_path / "spec.json")
    result = read_json(tmp_path / "result.json")
    assert result == {"status": "stopped", "result": {}}
    events = [json.loads(line) for line in (tmp_path / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [event["type"] for event in events] == ["started"]
    assert not (tmp_path / "artifact.zip").exists()


def test_mock_train_truncates_long_task_at_epoch_boundary(tmp_path):
    """超长任务截断：10 万轮的 mock 任务在第 3 次 check_stop 时停下，只发出 2 轮事件。"""
    spec = _spec(tmp_path, epochs=100000)
    runtime = _FakeRuntime(tmp_path, stop_after=3)
    with pytest.raises(Stopped):
        MockTrainer(spec, runtime).train()
    metrics = [event for event in runtime.events if event["type"] == "metric"]
    assert len(metrics) == 2  # 每轮先查取消：轮次边界截断，与真训练器的逐批查取消同一口径。
    assert runtime.checks == 3


def test_mock_trainers_advertised_when_mock_on(monkeypatch):
    """mock 开关打开时上报三个模拟训练器（本机无 torch 也能报）；关闭时口径不变。"""
    _mock_on(monkeypatch)
    assert trainer_registry.supported_trainers() == ["text-classifier-v1", "image-classifier-v1", "qwen-lora-v1"]
    monkeypatch.delenv(probe.MOCK_GPU_ENV, raising=False)
    assert trainer_registry.supported_trainers() == []  # 本机无 torch，真口径仍为空。


def test_run_job_mock_end_to_end_without_torch(monkeypatch, tmp_path):
    """端到端：mock 下 run_job 全程不导入 torch，训练成功、事件与产物齐全。"""
    _mock_on(monkeypatch)
    assert "torch" not in sys.modules
    write_json(tmp_path / "spec.json", _spec(tmp_path))
    run_job(tmp_path / "spec.json")
    assert "torch" not in sys.modules  # mock 训练全程未碰 torch。
    result = read_json(tmp_path / "result.json")
    assert result["status"] == "succeeded" and result["result"]["mock"] is True
    events = [json.loads(line) for line in (tmp_path / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [event["type"] for event in events] == ["started", "log", "metric", "metric", "metric"]
    assert len(validate_artifact((tmp_path / "artifact.zip").read_bytes(), "text-classifier-v1")) == 64


def test_mock_off_does_not_simulate(monkeypatch, tmp_path):
    """mock 关闭时不模拟：无 torch 的机器上真实训练路径失败，不产生 mock 产物。"""
    monkeypatch.delenv(probe.MOCK_GPU_ENV, raising=False)
    write_json(tmp_path / "spec.json", _spec(tmp_path))
    run_job(tmp_path / "spec.json")
    result = read_json(tmp_path / "result.json")
    assert result["status"] == "failed" and result["result"]["failure_code"] == "RUNTIME_ERROR"
    assert not (tmp_path / "artifact.zip").exists()


def test_executor_prepare_skips_downloads_when_mock_on(monkeypatch, tmp_path):
    """executor：mock 训练跳过数据与模型下载，spec 里路径留空、仍正常拉起子进程。"""
    from training_worker import executor as module
    _mock_on(monkeypatch)

    def no_download(*args, **kwargs):
        raise AssertionError("mock 训练不应下载输入文件")

    monkeypatch.setattr(module, "download", no_download)

    class _Process:
        pid = 12345

        def poll(self):
            return None

    monkeypatch.setattr(module.subprocess, "Popen", lambda *args, **kwargs: _Process())
    # prepare 在 mock 下不碰 client（不下载），用空桩即可。
    agent = SimpleNamespace(root=tmp_path, client=SimpleNamespace(),
                            args=SimpleNamespace(trainer_python=sys.executable, bundle="bundle"))
    executor = Executor(agent)
    path = tmp_path / "executions" / "exe_mock"
    journal = {"assignment": {"execution_id": "exe_mock", "kind": "train", "redelivered": False,
                              "snapshot": {"dataset_sha256": "abc", "model_sha256": "def"},
                              "device": {"kind": "cpu", "hardware_id": "cpu:0"}},
               "cursor": 0, "pid": None, "phase": "preparing"}
    executor.prepare(path, journal)
    spec = read_json(path / "spec.json")
    assert spec["dataset_path"] is None and spec["model_path"] is None
    assert read_json(path / "journal.json")["phase"] == "running"


def test_mock_qwen_artifact_validates(tmp_path):
    """mock qwen 产物：adapter 配对文件齐全，过后端 qwen 结构校验。"""
    spec = _spec(tmp_path, epochs=1, trainer_id="qwen-lora-v1")
    MockTrainer(spec, _FakeRuntime(tmp_path)).train()
    assert len(validate_artifact((tmp_path / "artifact.zip").read_bytes(), "qwen-lora-v1")) == 64
