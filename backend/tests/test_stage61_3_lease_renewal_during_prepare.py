from pathlib import Path
from types import SimpleNamespace
import sys
import time
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worker/src"))
from training_worker.client import WorkerError
from training_worker.executor import Executor
from training_worker.journal import read_json, write_json
from training_worker import executor as executor_module


class RecordingClient:
    def __init__(self):
        self.control_calls = []

    def request(self, *args):
        if args[0].endswith("/control"):
            self.control_calls.append(args[0])
        return {"finished": False, "stop": False, "calls": []}


def _assignment(execution_id):
    return {"execution_id": execution_id, "kind": "train",
            "snapshot": {"dataset_sha256": "a" * 64, "model_sha256": "b" * 64},
            "device": {"kind": "cpu", "hardware_id": "cpu:test"}}


def _executor(tmp_path, client):
    for eid, phase in (("exe_test", "preparing"), ("exe_other", "running")):
        write_json(tmp_path / "executions" / eid / "journal.json",
                   {"phase": phase, "pid": None, "cursor": 0, "assignment": _assignment(eid)})
    agent = SimpleNamespace(root=tmp_path, client=client,
                            args=SimpleNamespace(trainer_python="python3", bundle="bundle.pyz"))
    return Executor(agent)


def _stub_prepare(monkeypatch, download, interval=0.1):
    monkeypatch.setattr(executor_module, "mock_gpu_enabled", lambda: False)
    monkeypatch.setattr(executor_module, "download", download)
    monkeypatch.setattr(executor_module, "LEASE_RENEW_INTERVAL_SECONDS", interval)
    monkeypatch.setattr(executor_module.subprocess, "Popen",
                        lambda *args, **kwargs: SimpleNamespace(pid=12345))


def test_slow_download_renews_leases_for_all_active_executions(tmp_path, monkeypatch):
    # 61-3：prepare() 同步下两个文件（各 ≤64 MiB）可能超过 30 秒租约；
    # 下载期间后台线程每 10 秒给全部在队执行续一次租，下载结束即停。
    client = RecordingClient()

    def slow_download(*args):
        time.sleep(0.35)
        return tmp_path / "cache" / "object"

    _stub_prepare(monkeypatch, slow_download)
    executor = _executor(tmp_path, client)
    executor.prepare(tmp_path / "executions/exe_test", executor.active["exe_test"])
    for eid in ("exe_test", "exe_other"):
        calls = [call for call in client.control_calls if call == f"/executions/{eid}/control"]
        assert len(calls) >= 2, f"{eid} 在下载期间应至少续租两次，实际 {len(calls)} 次"
    assert read_json(tmp_path / "executions/exe_test/spec.json")["dataset_path"]
    assert executor.active["exe_test"]["phase"] == "running"
    stopped = len(client.control_calls)
    time.sleep(0.3)
    assert len(client.control_calls) == stopped, "下载结束后续租线程必须停下"


def test_failed_download_stops_renewal_thread(tmp_path, monkeypatch):
    # 61-3：下载失败（网络错误）时 prepare() 抛错，续租线程仍须停下，
    # 不留后台线程继续给已不在下载的执行续租。
    client = RecordingClient()

    def failing_download(*args):
        time.sleep(0.15)
        raise WorkerError(0, "NETWORK_ERROR", "受控网络错误")

    _stub_prepare(monkeypatch, failing_download)
    executor = _executor(tmp_path, client)
    with pytest.raises(WorkerError):
        executor.prepare(tmp_path / "executions/exe_test", executor.active["exe_test"])
    assert not (tmp_path / "executions/exe_test/spec.json").exists()
    assert executor.active["exe_test"]["phase"] == "preparing"
    stopped = len(client.control_calls)
    time.sleep(0.3)
    assert len(client.control_calls) == stopped, "下载失败后仍有续租调用，线程未停"


def test_prepare_without_downloads_does_not_renew(tmp_path, monkeypatch):
    # 61-3：缓存命中/无输入文件时 prepare() 不下载，续租线程起停在
    # 首个 10 秒周期之前，不应产生多余的 /control 调用。
    client = RecordingClient()
    monkeypatch.setattr(executor_module, "mock_gpu_enabled", lambda: False)
    monkeypatch.setattr(executor_module.subprocess, "Popen",
                        lambda *args, **kwargs: SimpleNamespace(pid=12345))
    executor = _executor(tmp_path, client)
    journal = executor.active["exe_test"]
    journal["assignment"]["snapshot"] = {}
    executor.prepare(tmp_path / "executions/exe_test", journal)
    assert client.control_calls == []
    assert executor.active["exe_test"]["phase"] == "running"


def test_failed_renewal_does_not_abort_download(tmp_path, monkeypatch):
    # 61-3：续租本身失败（例如瞬时断网）不能中断正在进行的下载；
    # 续租失败只打印，下轮 tick 或下次续租会再试。
    class FlakyClient(RecordingClient):
        def request(self, *args):
            if args[0].endswith("/control"):
                self.control_calls.append(args[0])
                raise WorkerError(0, "NETWORK_ERROR", "受控续租失败")
            return {"finished": False, "stop": False, "calls": []}

    client = FlakyClient()

    def slow_download(*args):
        time.sleep(0.25)
        return tmp_path / "cache" / "object"

    _stub_prepare(monkeypatch, slow_download)
    executor = _executor(tmp_path, client)
    executor.prepare(tmp_path / "executions/exe_test", executor.active["exe_test"])
    assert client.control_calls, "续租线程应在下载期间尝试续租"
    assert read_json(tmp_path / "executions/exe_test/spec.json")["dataset_path"]
    assert executor.active["exe_test"]["phase"] == "running"
