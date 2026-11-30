# -*- coding: utf-8 -*-
"""Stage 20B-2 重写：资源统计精细化与 PostgreSQL 并发/多物理机验收。"""
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worker/src"))

import pytest
from sqlalchemy import select

from conftest import login
from model_platform.database import utcnow
from model_platform.job_models import Execution, Job
from model_platform.services.catalog_filters import BUSINESS_ZONE
from test_jobs import fake_artifact, node_client, prepare, submit


def _stats(admin, query=""):
    result = admin.get(f"/api/v1/admin/statistics{query}")
    assert result.status_code == 200, result.text
    return result.json()["data"]


def _run_to_started(app, admin, workspace):
    """走完整协议建一个 CUDA 作业并上报 started 事件，返回 (worker, job, execution_id)。"""
    base, payload = prepare(app, admin, workspace)
    job = submit(admin, base, payload)
    with app.state.sessions() as db:
        db.get(Job, job["id"]).device_kind = "cuda"
        db.commit()
    worker = node_client(app, admin, workspace)
    lease = worker.post("/api/worker/v1/claim", json={}).json()["data"]
    assert lease["job_id"] == job["id"]
    execution_id = lease["execution_id"]
    assert worker.post(f"/api/worker/v1/executions/{execution_id}/events",
                       json={"seq": 1, "type": "started", "payload": {}}).status_code == 200
    return worker, job, execution_id


def test_started_event_stamps_started_at_and_running_execution_counts(app, admin, workspace):
    worker, job, execution_id = _run_to_started(app, admin, workspace)
    with app.state.sessions() as db:
        execution = db.get(Execution, execution_id)
        assert execution.started_at is not None
        assert execution.finished_at is None
        # 把开始时间拨回 600 秒前：运行中执行应按 now - started_at 动态累加。
        execution.started_at = utcnow() - timedelta(seconds=600)
        db.commit()
    resources = _stats(admin)["resources"]
    assert 590 <= resources["gpu_reserved_seconds"] < 900
    worker.close()


def test_finished_execution_uses_min_now_finished_at(app, admin, workspace):
    worker, job, execution_id = _run_to_started(app, admin, workspace)
    path = f"/api/worker/v1/executions/{execution_id}"
    assert worker.post(path + "/artifact", files={"file": ("artifact.zip", fake_artifact())}).status_code == 200
    assert worker.post(path + "/finish", json={"status": "succeeded", "result": {"accuracy": 0.5}}).status_code == 200
    with app.state.sessions() as db:
        execution = db.get(Execution, execution_id)
        assert execution.finished_at is not None
        # 开始于 3600 秒前、结束于 1800 秒前：应计 1800 秒，而不是到 now 的 3600 秒。
        execution.started_at = utcnow() - timedelta(seconds=3600)
        execution.finished_at = utcnow() - timedelta(seconds=1800)
        db.commit()
    resources = _stats(admin)["resources"]
    assert 1790 <= resources["gpu_reserved_seconds"] < 1900
    worker.close()


def test_statistics_filters_reach_resource_panel(app, admin, workspace):
    worker, job, execution_id = _run_to_started(app, admin, workspace)
    with app.state.sessions() as db:
        execution = db.get(Execution, execution_id)
        execution.started_at = utcnow() - timedelta(seconds=600)
        db.commit()
    assert _stats(admin)["resources"]["gpu_reserved_seconds"] >= 590
    # “明天”按业务时区（Asia/Shanghai）算：测试机是 UTC，00:00–08:00 CST 这段时间
    # 机器本地 date.today() 会比业务日期晚一天，直接用它算明天会筛不掉当天作业。
    tomorrow = (datetime.now(BUSINESS_ZONE).date() + timedelta(days=1)).isoformat()
    filtered = _stats(admin, f"?created_from={tomorrow}")["resources"]
    assert filtered["gpu_reserved_seconds"] == 0
    assert filtered["storage_bytes"] == 0
    assert _stats(admin, "?creator=不存在的名字")["resources"]["gpu_reserved_seconds"] == 0
    assert _stats(admin, "?creator=测试管理员")["resources"]["gpu_reserved_seconds"] >= 590
    worker.close()


def test_migration_0018_round_trip(tmp_path):
    from alembic import command
    from sqlalchemy import inspect

    from model_platform.cli import alembic_config
    from model_platform.database import make_engine

    engine = make_engine(f"sqlite:///{tmp_path / 'mig.sqlite3'}")
    try:
        with engine.begin() as connection:
            config = alembic_config(connection)
            command.upgrade(config, "head")
            assert "started_at" in {column["name"] for column in inspect(connection).get_columns("executions")}
            # 0019 已接在 0018 之后成为链头，降级一步只会降掉 0019；用明确版本降到 0017 才测到 0018 的回退。
            command.downgrade(config, "0017_workspace_governance")
            assert "started_at" not in {column["name"] for column in inspect(connection).get_columns("executions")}
            command.upgrade(config, "head")
            assert "started_at" in {column["name"] for column in inspect(connection).get_columns("executions")}
    finally:
        engine.dispose()


def test_postgres_ci_job_runs_full_suite_on_postgres_17():
    text = (Path(__file__).resolve().parents[2] / ".github/workflows/backend-postgres.yml").read_text(encoding="utf-8")
    assert "postgres:17" in text
    assert "services:" in text
    assert "MT_DATABASE_URL" in text and "postgresql+psycopg://" in text
    assert "python -m pytest -q" in text
    # 全量套件（含 test_concurrency.py 的并发锁竞争测试），不是只抽几项。
    assert "backend/requirements.txt" in text


# --- Worker 探针：cgroup v2 优先，区分容器配额与宿主机总量 ---

from training_worker import probe


def _cgroup(tmp_path, files):
    root = tmp_path / "cgroup"
    root.mkdir()
    for name, content in files.items():
        (root / name).write_text(content, encoding="utf-8")
    return root


def test_cgroup_v2_memory_and_cpu_quota(tmp_path):
    root = _cgroup(tmp_path, {"memory.current": "52428800\n", "memory.max": "104857600\n",
                              "cpu.max": "50000 100000\n"})
    assert probe.cgroup_memory(root) == (100, 50)
    assert probe.cpu_quota(root) == 0.5


def test_cgroup_v1_fallback_and_unlimited(tmp_path):
    root = _cgroup(tmp_path, {"memory.usage_in_bytes": "20971520\n",
                              "memory.limit_in_bytes": "9223372036854771712\n",
                              "cpu.cfs_quota_us": "200000\n", "cpu.cfs_period_us": "100000\n"})
    # v1 不受限的哨兵大值按无上限处理，只返回已用量。
    assert probe.cgroup_memory(root) == (None, 20)
    assert probe.cpu_quota(root) == 2.0


def test_cgroup_v2_unlimited_and_missing(tmp_path):
    root = _cgroup(tmp_path, {"memory.current": "1048576\n", "memory.max": "max\n", "cpu.max": "max 100000\n"})
    assert probe.cgroup_memory(root) == (None, 1)
    assert probe.cpu_quota(root) is None
    assert probe.cgroup_memory(tmp_path / "nope") == (None, None)
    assert probe.cpu_quota(tmp_path / "nope") is None


def test_devices_cpu_entry_carries_cgroup_limit(monkeypatch, tmp_path):
    root = _cgroup(tmp_path, {"memory.max": "104857600\n"})
    monkeypatch.setattr(probe, "CGROUP_ROOT", root)
    hardware, _errors = probe.devices("fp-test")
    cpu = hardware[0]
    assert cpu["kind"] == "cpu" and cpu["memory_limit_mb"] == 100
    assert cpu["memory_mb"] > 0  # 宿主机总量不受容器配额影响。


def test_full_probe_reports_cgroup_fields(monkeypatch, tmp_path):
    root = _cgroup(tmp_path, {"memory.current": "52428800\n", "memory.max": "104857600\n",
                              "cpu.max": "50000 100000\n"})
    monkeypatch.setattr(probe, "CGROUP_ROOT", root)
    result = probe.full_probe("fp-test", sys.executable, Path(__file__).resolve().parents[2] / "worker/src")
    assert result["memory_limit_mb"] == 100
    assert result["memory_used_mb"] == 50
    assert result["cpu_quota"] == 0.5
    assert result["memory_mb"] > 0
