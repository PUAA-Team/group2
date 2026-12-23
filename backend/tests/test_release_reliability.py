from fastapi.testclient import TestClient
from sqlalchemy import event, select

from model_platform.job_models import Execution
from model_platform.main import create_app
from test_jobs import prepare, node_client, submit


def test_training_list_batch_loading_uses_bounded_queries(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    for n in range(22):
        created = admin.post(base + "/jobs", json={**payload, "name": f"合成性能任务 {n:02}"})
        assert created.status_code == 201
    statements = []

    def observe(_conn, _cursor, statement, _params, _context, _many):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement.lower())

    event.listen(app.state.engine, "before_cursor_execute", observe)
    try:
        response = admin.get(base + "/jobs", params={"q": "合成性能任务", "page_size": 20})
    finally:
        event.remove(app.state.engine, "before_cursor_execute", observe)
    assert response.status_code == 200
    value = response.json()
    assert value["pagination"]["total"] == 22 and len(value["data"]) == 20
    assert all(row["model_name"] and row["dataset_name"] and "artifact_key" not in row for row in value["data"])
    assert sum("from jobs" in sql for sql in statements) == 2  # count + page, not +20 refetches
    assert sum("from model_versions" in sql for sql in statements) == 1
    assert sum("from dataset_versions" in sql for sql in statements) == 1


def test_control_plane_restart_preserves_queue_and_execution(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    assigned = submit(admin, base, {**payload, "name": "已启动合成运行"})
    waiting = submit(admin, base, {**payload, "name": "排队合成运行"})
    with node_client(app, admin, workspace) as old_worker:
        claim = old_worker.post("/api/worker/v1/claim", json={})
        assert claim.status_code == 200 and claim.json()["data"]["job_id"] == assigned["id"]
        execution = claim.json()["data"]["execution_id"]
        path = f"/api/worker/v1/executions/{execution}"
        ack = old_worker.post(path + "/events", json={"seq": 1, "type": "started", "payload": {}})
        assert ack.status_code == 200
        authenticator = old_worker.headers["Authorization"]

    app.state.engine.dispose()
    restarted = create_app(app.state.settings)
    try:
        with TestClient(restarted) as worker, TestClient(restarted) as observer:
            worker.headers["Authorization"] = authenticator
            observer.cookies.update(admin.cookies)
            assert observer.get("/readyz").status_code == 200
            assert observer.get(base + f"/jobs/{waiting['id']}").json()["data"]["status"] == "queued"
            recovered = worker.post("/api/worker/v1/claim", json={}).json()["data"]
            assert recovered["execution_id"] == execution and recovered["redelivered"]
            assert observer.get(base + f"/jobs/{assigned['id']}/events").json()["data"][0]["seq"] == 1
            replay = worker.post(path + "/events", json={"seq": 1, "type": "started", "payload": {}})
            assert replay.status_code == 200
            with restarted.state.sessions() as db:
                assert db.scalars(select(Execution.id).where(Execution.job_id == assigned["id"])).all() == [execution]
    finally:
        restarted.state.engine.dispose()
