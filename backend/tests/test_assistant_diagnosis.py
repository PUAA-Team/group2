import json

import pytest

from model_platform.errors import Problem
from model_platform.operations_runner import run_assistant
from model_platform.services.assistant_outputs import normalize
from test_assistants import authorize, connection, mock_completion, preview, queue
from test_jobs import node_client, prepare, submit


@pytest.mark.parametrize("index", [True, "1", 1.0])
def test_annotation_does_not_coerce_sample_numbers(index):
    with pytest.raises(Problem) as error:
        normalize("annotation", json.dumps({"samples": [{"index": index, "value": "L0"}]}),
                  {"sample_indices": [1], "label_codes": {"L0": "yes"}, "task_type": "text_classification"})
    assert error.value.code == "INVALID_OUTPUT"


@pytest.mark.parametrize("refs", [[True], ["1"], [1.0], [1, 1]])
def test_log_references_are_distinct_integers(refs):
    output = {"summary": "摘要", "causes": [{"reason": "原因", "evidence": refs, "steps": ["检查"]}]}
    with pytest.raises(Problem) as error:
        normalize("logs", json.dumps(output), {"evidence": [1]})
    assert error.value.code == "INVALID_OUTPUT"


def test_failed_training_preview_confirmation_and_repair(app, admin, workspace, monkeypatch):
    base, payload = prepare(app, admin, workspace)
    job = submit(admin, base, payload)
    with node_client(app, admin, workspace) as worker:
        eid = worker.post("/api/worker/v1/claim", json={}).json()["data"]["execution_id"]
        path = f"/api/worker/v1/executions/{eid}"
        for seq in (1, 2):
            event = {"seq": seq, "type": "log", "payload": {"message": f"line {seq} token=private-value"}}
            assert worker.post(path + "/events", json=event).status_code == 200
        failure = {"failure_stage": "training", "failure_code": "OUT_OF_MEMORY", "unrelated": "hidden"}
        response = worker.post(path + "/finish", json={"status": "failed", "result": failure, "error": "内存不足"})
        assert response.status_code == 200, response.text
    identifier = connection(admin)
    authorize(admin, base, identifier, scopes=["logs"])
    # 任务结束也会追加日志。本例仅分析 Worker 上报的第二行。
    body = {"purpose": "logs", "source_id": job["id"], "log_start": 2, "log_end": 2}
    assert admin.post(base + "/assistant-requests", json={**body, "connection_id": identifier}).status_code == 403
    authorize(admin, base, identifier)
    calls = mock_completion(monkeypatch, {"summary": "内存不足", "causes": [
        {"reason": "批量过大", "evidence": [2], "steps": ["检查内存"]}],
        "suggestions": [{"field": "batch_size", "value": 4, "reason": "降低占用"}]})
    item = preview(admin, base, identifier, **body)
    text = item["preview"]["text"]
    context = json.loads(text)
    assert context["failure_stage"] == "training" and context["failure_code"] == "OUT_OF_MEMORY"
    assert "private-value" not in text and "hidden" not in text and "inference" not in context["config"]
    assert [row["seq"] for row in context["logs"]] == [2] and not calls
    selected = preview(admin, base, identifier, purpose="logs", source_id=job["id"],
                       execution_id=eid, log_seqs=[2])
    lines = json.loads(selected["preview"]["text"])
    assert lines["logs"] == context["logs"] and not lines["error"]
    assert "failure_stage" not in lines and "failure_code" not in lines
    queue(admin, base, item)
    assert run_assistant(app.state.sessions, app.state.settings) and len(calls) == 1
    path = base + "/assistant-requests/" + item["id"]
    assert admin.get(path).json()["data"]["status"] == "succeeded"
    adoption = admin.post(path + "/apply", json={"fields": ["batch_size"]}).json()["data"]
    target = adoption["target"]["job_id"]
    draft = admin.get(base + "/jobs/" + target).json()["data"]
    original = admin.get(base + "/jobs/" + job["id"]).json()["data"]
    assert draft["status"] == "draft" and draft["config"]["batch_size"] == 4
    assert original["status"] == "failed" and original["config"]["batch_size"] == 8
    assert admin.get(path).json()["data"]["adoption"]["target"]["job_id"] == target
