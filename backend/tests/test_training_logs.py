import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from model_platform.assistant_schemas import AssistantPrepare
from model_platform.operations_runner import run_assistant
from test_assistants import authorize, connection, mock_completion, queue
from test_jobs import node_client, prepare, submit


@pytest.mark.parametrize("extra", [
    {"execution_id": "e"}, {"log_seqs": [1]}, {"execution_id": "e", "log_seqs": []},
    {"execution_id": "e", "log_seqs": [1, 1]}, {"execution_id": "e", "log_seqs": [True]},
    {"execution_id": "e", "log_seqs": [0]}, {"execution_id": "e", "log_seqs": list(range(1, 52))},
    {"execution_id": "e", "log_seqs": [1], "log_start": 1},
    {"purpose": "annotation", "sample_indices": [0], "execution_id": "e", "log_seqs": [1]},
])
def test_invalid_selection(extra):
    with pytest.raises(ValidationError):
        AssistantPrepare(**{"purpose": "logs", "source_id": "j", "connection_id": "c", **extra})


def test_exact_logs_do_not_include_neighbours_or_task_error(app, admin, workspace, monkeypatch):
    base, payload = prepare(app, admin, workspace)
    job = submit(admin, base, payload)
    identifier = connection(admin)
    authorize(admin, base, identifier)
    calls = mock_completion(monkeypatch, {"summary": "已核对",
        "causes": [{"reason": "证据不足", "evidence": [2, 4], "steps": ["检查配置"]}]})
    with node_client(app, admin, workspace) as worker:
        eid = worker.post("/api/worker/v1/claim", json={}).json()["data"]["execution_id"]
        path = f"/api/worker/v1/executions/{eid}"
        for seq, text in enumerate([None, "token=example-credential", "未选择的记录", "模型加载"], 1):
            event = {"seq": seq, "type": "log" if text else "started", "payload": {"message": text} if text else {}}
            assert worker.post(path + "/events", json=event).status_code == 200
        outcome = {"status": "failed", "error": "未选择的错误", "result": {"failure_stage": "model_loading"}}
        for _ in range(2):
            assert worker.post(path + "/finish", json=outcome).status_code == 200
    job_url = base + "/jobs/" + job["id"]
    logs = admin.get(job_url + "/events?after=4").json()["data"]
    assert len(logs) == 1 and logs[0]["payload"] == {"level": "ERROR", "message": "模型加载失败"}
    download = admin.get(job_url + "/logs").text
    display = admin.get(job_url + "/events").json()["data"][1]["payload"]["message"]
    assert "未选择的错误" not in download
    assert "example-credential" not in download and "example-credential" not in display
    assert "已脱敏" in display and display in download
    url = base + "/assistant-requests"
    body = {"purpose": "logs", "source_id": job["id"], "connection_id": identifier}
    for execution, seqs in [(eid, [1, 2]), (eid, [2, 8]), ("wrong", [2])]:
        r = admin.post(url, json={**body, "execution_id": execution, "log_seqs": seqs})
        assert r.status_code == 409 and r.json()["error"]["code"] == "STALE_LOGS"
    old = admin.post(url, json={**body, "log_start": 2, "log_end": 4}).json()["data"]
    assert old["source"]["evidence"] == [2, 3, 4]
    r = admin.post(url, json={**body, "execution_id": eid, "log_seqs": [4, 2]})
    assert r.status_code == 201, r.text
    item = r.json()["data"]
    assert item["source"]["evidence"] == [2, 4] and item["source"]["execution_id"] == eid
    text = item["preview"]["text"]
    assert "未选择" not in text and "example-credential" not in text and "已脱敏" in text
    assert not calls
    queue(admin, base, item)
    assert run_assistant(app.state.sessions, app.state.settings)
    done = admin.get(url + "/" + item["id"]).json()["data"]
    assert done["status"] == "succeeded" and done["result"]["causes"][0]["evidence"] == [2, 4]
    assert len(calls) == 1


def test_worker_epoch_is_a_real_log_event(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "worker/src"))
    from training_worker.runner import Runtime
    from training_worker.training_logs import log_epoch
    runtime = Runtime.__new__(Runtime)
    runtime.root, runtime.sequence = tmp_path, 0
    log_epoch(runtime, 1, 2, 3, 0.125)
    log_epoch(runtime, 2, 2, 6, 0.1, 0.0, 0.875, 0.0)
    rows = [json.loads(line) for line in (tmp_path / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["seq"] for r in rows] == [1, 2]
    assert all(r["type"] == "log" and r["payload"]["level"] == "INFO" and r["payload"]["time"] for r in rows)
    assert "val_loss" not in rows[0]["payload"]["message"]
    assert "val_loss=0" in rows[1]["payload"]["message"] and "accuracy=0.8750" in rows[1]["payload"]["message"]
