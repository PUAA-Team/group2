"""Stage 42-5：Mock 与真机切换收尾（21-1 残留）。

mock 开关统一收口：cli.py 里 agent/mock-agent 两种入口在 mock 开关打开时都
打印 mock 横幅（只直接设环境变量再跑 agent 的入口此前无标记）；Worker 侧环境
变量记进 worker/.env.example；统计口径核查：mock 任务只认领 CPU 作业，不计入
GPU 预留时长，mock 产物是真实落盘的 StoredObject、文件存储统计按真实占用计入，
mock 推理不写 AssistantRequest、不产生 Token 统计（核查结论见实施与验收文档）。
"""
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worker/src"))

from training_worker import cli as cli_module
from training_worker.probe import MOCK_GPU_ENV

from model_platform.database import utcnow
from model_platform.job_models import Execution
from test_jobs import fake_artifact, node_client, prepare, submit


def _run_cli(monkeypatch, argv):
    monkeypatch.setattr(sys, "argv", ["cli", *argv])
    cli_module.main()


def _fake_agent(monkeypatch, started):
    class _FakeAgent:
        def __init__(self, args):
            started["args"] = args

        def run(self):
            started["ran"] = True

    monkeypatch.setattr("training_worker.agent.Agent", _FakeAgent)


def test_agent_with_mock_env_prints_mock_banner(monkeypatch, tmp_path, capsys):
    """启动日志标记：直接设环境变量再跑 agent，同样打印 mock 横幅。"""
    monkeypatch.setenv(MOCK_GPU_ENV, "1")
    started = {}
    _fake_agent(monkeypatch, started)
    _run_cli(monkeypatch, ["agent", "--controller", "http://127.0.0.1:8000",
                           "--state-dir", str(tmp_path), "--allow-http"])
    assert started["ran"] is True
    assert "Mock Worker" in capsys.readouterr().out


def test_agent_without_mock_env_prints_no_banner(monkeypatch, tmp_path, capsys):
    """启动日志标记：开关关闭时跑 agent，不打印 mock 横幅。"""
    monkeypatch.delenv(MOCK_GPU_ENV, raising=False)
    started = {}
    _fake_agent(monkeypatch, started)
    _run_cli(monkeypatch, ["agent", "--controller", "http://127.0.0.1:8000",
                           "--state-dir", str(tmp_path), "--allow-http"])
    assert started["ran"] is True
    assert "Mock Worker" not in capsys.readouterr().out


def _stats(admin):
    result = admin.get("/api/v1/admin/statistics")
    assert result.status_code == 200, result.text
    return result.json()["data"]["resources"]


def test_mock_cpu_execution_excluded_from_gpu_reserved_time(app, admin, workspace):
    """统计口径：mock 任务是 CPU 作业（结果标 mock），跑满 600 秒也不计入 GPU 预留时长；
    mock 产物是真实落盘的 StoredObject，文件存储统计按真实占用计入。"""
    base, payload = prepare(app, admin, workspace)
    job = submit(admin, base, payload)
    worker = node_client(app, admin, workspace)
    lease = worker.post("/api/worker/v1/claim", json={}).json()["data"]
    assert lease["job_id"] == job["id"]
    execution_id = lease["execution_id"]
    assert worker.post(f"/api/worker/v1/executions/{execution_id}/events",
                       json={"seq": 1, "type": "started", "payload": {}}).status_code == 200
    before = _stats(admin)["storage_bytes"]
    artifact = fake_artifact()
    assert worker.post(f"/api/worker/v1/executions/{execution_id}/artifact",
                       files={"file": ("artifact.zip", artifact)}).status_code == 200
    assert worker.post(f"/api/worker/v1/executions/{execution_id}/finish",
                       json={"status": "succeeded",
                             "result": {"mock": True, "accuracy": 0.9}}).status_code == 200
    with app.state.sessions() as db:
        execution = db.get(Execution, execution_id)
        # 开始时间拨回 600 秒前：若被误算进 GPU 预留时长，这里会是约 600 秒。
        execution.started_at = utcnow() - timedelta(seconds=600)
        db.commit()
    resources = _stats(admin)
    assert resources["gpu_reserved_seconds"] == 0
    assert resources["storage_bytes"] - before == len(artifact)
    current = admin.get(base + f"/jobs/{job['id']}").json()["data"]
    assert current["status"] == "succeeded"
    assert current["result"].get("mock") is True
    worker.close()
