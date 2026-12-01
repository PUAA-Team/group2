"""Stage 61-2 uncertain 阶段无结果执行超时自动回收（60-5 残留，核查先行）。

核查结论（详见 docs/stage61-2/实施与验收.md）：uncertain + 无 result.json
+ 无 spec.json 的执行不可能再有训练子进程写出结果——spec.json 只在
prepare() 里、Popen 之前写出，且 write_json 是原子替换；继续隔离只会让
活着的 Agent 每轮调 /control 续租、作业与设备永远卡住（租约回收只在
claim() 时跑，满槽节点根本不再调 claim）。因此 Worker 侧自己写出结案
结果、走正常 /finish 流程：已要求停止时落为已停止，否则落为启动失败
（failure_code LAUNCH_UNCONFIRMED，已进 CODE_TYPES，归为节点异常）。
launching 阶段（或 uncertain 但已有 spec.json）仍可能有孤儿训练子进程
在跑，保持隔离、人工核查，不在本阶段范围内。
"""
from pathlib import Path
from types import SimpleNamespace
import sys

import pytest
from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worker/src"))
from training_worker.executor import Executor
from training_worker.journal import read_json, write_json

from model_platform.job_models import Job
from model_platform.services.job_failures import classify_failure, classify_failure_sql


class RecordingClient:
    def __init__(self, stop=False):
        self.calls = []
        self.stop = stop

    def request(self, *args):
        self.calls.append(args[0])
        return {"finished": False, "stop": self.stop, "calls": []}


def agent(tmp_path, client):
    return SimpleNamespace(root=tmp_path, client=client, args=SimpleNamespace())


def finished_calls(client):
    return [call for call in client.calls if call.endswith("/finish")]


def test_uncertain_without_spec_finishes_as_failed(tmp_path):
    client = RecordingClient()
    executor = Executor(agent(tmp_path, client))
    executor.launch({"execution_id": "exe_test", "redelivered": True})
    executor.tick()
    assert not executor.active
    result = read_json(tmp_path / "executions/exe_test/result.json")
    assert result["status"] == "failed"
    assert result["result"] == {"failure_stage": "launching", "failure_code": "LAUNCH_UNCONFIRMED"}
    assert "spec.json" in result["error"]
    assert read_json(tmp_path / "executions/exe_test/journal.json")["acknowledged"] is True
    assert finished_calls(client) == ["/executions/exe_test/finish"]


def test_uncertain_without_spec_finishes_as_stopped_on_stop(tmp_path):
    client = RecordingClient(stop=True)
    executor = Executor(agent(tmp_path, client))
    executor.launch({"execution_id": "exe_test", "redelivered": True})
    executor.tick()
    assert not executor.active
    assert (tmp_path / "executions/exe_test/cancel.json").exists()
    assert read_json(tmp_path / "executions/exe_test/result.json") == {"status": "stopped", "result": {}}
    assert finished_calls(client) == ["/executions/exe_test/finish"]


def test_uncertain_with_spec_stays_quarantined(tmp_path):
    # uncertain 但已有 spec.json：理论上不应出现（prepare 未跑过就不应有
    # spec），一旦出现仍按安全默认保持隔离，不伪造结案。
    client = RecordingClient()
    executor = Executor(agent(tmp_path, client))
    executor.launch({"execution_id": "exe_test", "redelivered": True})
    write_json(tmp_path / "executions/exe_test/spec.json", {})
    executor.tick()
    assert executor.active["exe_test"]["phase"] == "uncertain"
    assert not (tmp_path / "executions/exe_test/result.json").exists()
    assert finished_calls(client) == []


def test_launching_without_spec_stays_quarantined(tmp_path):
    # launching 阶段不在本阶段范围内：prepare 已把阶段写成 launching，
    # 孤儿训练子进程可能正在跑（或正要写出结果），继续保持隔离。
    directory = tmp_path / "executions/exe_test"
    write_json(directory / "journal.json", {"phase": "launching", "pid": None, "cursor": 0,
        "assignment": {"execution_id": "exe_test"}})
    client = RecordingClient()
    executor = Executor(agent(tmp_path, client))
    executor.tick()
    assert executor.active["exe_test"]["phase"] == "launching"
    assert not (directory / "result.json").exists()
    assert finished_calls(client) == []


def test_launch_unconfirmed_code_classifies_as_worker_error():
    job = SimpleNamespace(
        result={"failure_stage": "launching", "failure_code": "LAUNCH_UNCONFIRMED"},
        error="Worker 未能确认启动状态：执行被重新下发，但本地没有启动记录。")
    assert classify_failure(job) == ("worker_error", "节点异常")
    query = select(Job).where(classify_failure_sql() == "worker_error")
    for dialect in (sqlite.dialect(), postgresql.dialect()):
        compiled = query.compile(dialect=dialect)
        sql = str(compiled)
        assert "CASE" in sql and "WHEN" in sql
        assert "LAUNCH_UNCONFIRMED" in compiled.params.values()
