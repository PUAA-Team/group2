"""Stage 42-4：Mock 节点一键接入与心跳冒烟（21-1 残留）。

cli.py 新增 mock-agent 子命令：与 agent 同一套接入参数，进程内打开
MT_WORKER_MOCK_GPU=1（mock 探针 + mock 训练 + mock 推理）并打印 mock 横幅，
一条命令起 mock Worker，向本地后端注册、心跳、领 mock 任务并回传。
另修 42-1/42-2/42-3 未暴露的缺口：RUNTIME_CODE 里 import torch 失败会直接
跳过训练器清单上报，无 torch 的机器上 mock 节点 runtime["trainers"] 为空，
后端 runtime_fits 永远不命中、节点领不到任务；本阶段把训练器清单与 torch
探针解耦，mock 下无 torch 也上报三个模拟训练器与推理契约版本。
"""
import io
import json
import os
import signal
import sys
import threading
import time
import zipapp
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worker/src"))

from training_worker import cli as cli_module
from training_worker.client import WorkerError
from training_worker.probe import MOCK_GPU_ENV

from test_compute import enrollment
from test_jobs import prepare, submit


def _run_cli(monkeypatch, argv):
    monkeypatch.setattr(sys, "argv", ["cli", *argv])
    cli_module.main()


def test_mock_agent_sets_mock_env_and_starts_agent(monkeypatch, tmp_path, capsys):
    """CLI 接线：mock-agent 打开 mock 开关、打印横幅、按原参数起 Agent；agent 不开。"""
    monkeypatch.delenv(MOCK_GPU_ENV, raising=False)
    started = {}

    class _FakeAgent:
        def __init__(self, args):
            started["args"] = args

        def run(self):
            started["ran"] = True

    monkeypatch.setattr("training_worker.agent.Agent", _FakeAgent)
    _run_cli(monkeypatch, ["mock-agent", "--controller", "http://127.0.0.1:8000",
                           "--state-dir", str(tmp_path), "--join-code-stdin", "--allow-http"])
    assert started["ran"] is True
    assert started["args"].controller == "http://127.0.0.1:8000"
    assert started["args"].state_dir == str(tmp_path)
    assert started["args"].join_code_stdin is True
    assert started["args"].allow_http is True
    assert os.environ[MOCK_GPU_ENV] == "1"
    assert "Mock Worker" in capsys.readouterr().out
    # agent 子命令不碰 mock 开关：先把 mock-agent 设的值清掉（直接 pop，不能再调
    # monkeypatch.delenv——它会把 "1" 记成待恢复值，泄漏到后续测试）。
    os.environ.pop(MOCK_GPU_ENV, None)
    started.clear()
    _run_cli(monkeypatch, ["agent", "--controller", "http://127.0.0.1:8000",
                           "--state-dir", str(tmp_path), "--allow-http"])
    assert started["ran"] is True
    assert MOCK_GPU_ENV not in os.environ


def test_mock_agent_end_to_end_register_heartbeat_claim_train(monkeypatch, tmp_path, app, admin, workspace):
    """端到端冒烟：真实 Agent（线程内）+ 真实后端（TestClient 传输适配）：
    注册 → 心跳 → 领 CPU 训练任务 → mock 训练回传事件与产物 → 作业成功且结果标 mock。"""
    import os
    monkeypatch.setenv(MOCK_GPU_ENV, "1")
    # Worker 以 zipapp 为 bundle：与 Dockerfile 的打包口径一致，子进程直接跑它。
    worker_src = Path(__file__).resolve().parents[2] / "worker/src"
    pyz = tmp_path / "worker.pyz"
    zipapp.create_archive(str(worker_src), str(pyz), main="training_worker.cli:main")
    assert pyz.exists()

    _, code = enrollment(admin, workspace)
    base, payload = prepare(app, admin, workspace)
    job = submit(admin, base, payload)

    calls = []
    with TestClient(app) as worker_client:
        def _request(path, body=None, key=None, method=None, timeout=15):
            calls.append(path)
            headers = {"Authorization": "Bearer " + key} if key else {}
            if body is None:
                response = worker_client.get("/api/worker/v1" + path, headers=headers)
            else:
                response = worker_client.post("/api/worker/v1" + path, json=body, headers=headers)
            if response.status_code >= 400:
                error = response.json().get("error", {})
                raise WorkerError(response.status_code, error.get("code", "HTTP_ERROR"),
                                  error.get("message", "控制端请求失败"), error.get("details"))
            return response.json()["data"]

        class _Client:
            """只替换 HTTP 传输：Agent 的注册/心跳/认领/事件回传逻辑本身全部真实走。
            注意：Bearer 凭据必须是 Agent 自己生成的 state["credential"]，不是测试的随机 key。"""

            def __init__(self, controller, key=None, allow_http=False):
                self.controller, self.key = controller, key

            def request(self, path, body=None, method=None, timeout=15):
                return _request(path, body, self.key, method, timeout)

        def _upload(client, execution_id, path):
            # executor 的产物上传走 urllib 直连真实地址，测试里改走同一 TestClient。
            with path.open("rb") as handle:
                response = worker_client.post(f"/api/worker/v1/executions/{execution_id}/artifact",
                                              files={"file": ("artifact.zip", handle, "application/zip")},
                                              headers={"Authorization": "Bearer " + client.key})
            assert response.status_code == 200, response.text
            return response.json()["data"]

        def _no_download(*args, **kwargs):
            raise AssertionError("mock 任务不应下载输入文件")

        monkeypatch.setattr("training_worker.agent.Client", _Client)
        monkeypatch.setattr("training_worker.executor.upload", _upload)
        monkeypatch.setattr("training_worker.executor.download", _no_download)
        # Agent 在线程里跑：signal.signal 只允许主线程，测试里改为空操作。
        monkeypatch.setattr(signal, "signal", lambda *args, **kwargs: None)
        monkeypatch.setattr(sys, "stdin", io.StringIO(code + "\n"))

        state_dir = tmp_path / "worker-state"
        args = SimpleNamespace(controller="http://127.0.0.1:8000", state_dir=str(state_dir),
                               trainer_python=sys.executable, slots=2, join_code_stdin=True,
                               allow_http=True, model_cache=None, bundle=str(pyz))
        from training_worker.agent import Agent
        agent = Agent(args)
        errors = []

        def _run():
            try:
                agent.run()
            except Exception as error:  # 线程内异常要带回主线程，否则冒烟超时才暴露。
                errors.append(error)

        thread = threading.Thread(target=_run, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 90
            current = None
            while time.monotonic() < deadline:
                current = admin.get(base + f"/jobs/{job['id']}").json()["data"]
                if current["status"] in {"succeeded", "failed"}:
                    break
                time.sleep(0.5)
            else:
                raise AssertionError(f"mock 训练作业 90 秒内未结束，当前状态：{current['status']}")
            assert not errors, f"Agent 线程异常：{errors!r}"
            assert current["status"] == "succeeded", current.get("error")
            assert current["result"].get("mock") is True
            assert current["output_model_version_id"]
            assert any(path == "/heartbeat" for path in calls), "Agent 未发过心跳"
            assert any(path == "/claim" for path in calls), "Agent 未认领过任务"
            events = admin.get(base + f"/jobs/{job['id']}/events").json()["data"]
            metrics = [event for event in events if event["type"] == "metric"]
            assert [event["payload"]["epoch"] for event in metrics] == [1, 2]
            nodes = admin.get("/api/v1/admin/nodes").json()
            assert nodes["pagination"]["total"] == 1
            node = admin.get(f"/api/v1/resources/nodes/{nodes['data'][0]['id']}").json()["data"]
            assert node["last_seen_at"], "节点注册后无心跳时间"
            assert any(device["name"] == "mock GeForce RTX 4090" for device in node["devices"]), \
                "节点设备里没有 mock GPU，探针未按 mock 上报"
        finally:
            (state_dir / "stop-request.json").write_text("{}", encoding="utf-8")
            thread.join(timeout=15)
        assert not thread.is_alive(), "Agent 线程未在 15 秒内退出"
        assert not errors, f"Agent 线程异常：{errors!r}"
        state = json.loads((state_dir / "node-state.json").read_text(encoding="utf-8"))
        assert state["node_id"] == nodes["data"][0]["id"]
