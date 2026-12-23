"""Official program with real DB/Worker event intake, not a fake board."""
import time
import json

from fastapi.testclient import TestClient

from model_platform.services import tensorboard_viewer as viewer_module
from conftest import create_group, create_user, login
from test_jobs import node_client, prepare, submit
from test_training_observability import distribution, event


def wait_response(client, url, predicate):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        value = client.get(url)
        assert value.status_code == 200, value.text[:200]
        if predicate(value):
            return value
        time.sleep(.25)
    raise AssertionError(f"TensorBoard did not reload {url}")


def test_live_official_tensorboard_scoped_incremental(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    job = submit(admin, base, payload)
    root = f"{base}/jobs/{job['id']}/tensorboard/view/"
    with node_client(app, admin, workspace) as worker:
        execution = worker.post("/api/worker/v1/claim", json={}).json()["data"]["execution_id"]
        events = f"/api/worker/v1/executions/{execution}/events/batch"
        assert worker.post(events, json={"events": [
            event(1, "started", {}),
            event(2, "metric", {"epoch": 1, "step": 3, "loss": .7, "val_accuracy": .5}),
            event(3, "distribution", distribution()),
        ]}).status_code == 200
        html = admin.get(root)
        assert html.status_code == 200, html.text[:200]
        assert "<title>TensorBoard</title>" in html.text and "tb-relative-root" in html.text
        environment = admin.get(root + "data/environment").json()
        assert environment["version"] == "2.22.0" and "debug" not in environment
        assert admin.get(root + "index.js").status_code == 200
        tags = wait_response(admin, root + "data/plugin/scalars/tags", lambda r: "loss/train" in r.text).json()
        run = next(iter(tags))
        query = root + f"data/plugin/scalars/scalars?run={run}&tag=loss/train"
        assert len(admin.get(query).json()) == 1
        native = root + "experiment/defaultExperimentId/data/plugin/timeseries/timeSeries"
        series = [{"run": run, "tag": "loss/train", "plugin": "scalars"}]
        data = admin.post(native, files={"requests": (None, json.dumps(series))},
                          headers={"Origin": app.state.settings.allowed_origins[0]})
        assert data.status_code == 200, data.text
        assert "0.699" in data.text or "0.7" in data.text
        assert admin.post(native.replace("defaultExperimentId", "other"), files={"requests": (None, json.dumps(series))},
                          headers={"Origin": app.state.settings.allowed_origins[0]}).status_code == 404
        # Immutable actual submitted configuration is available to HParams.
        experiment = root + "experiment/defaultExperimentId/data/plugin/hparams/experiment"
        hp = admin.post(experiment, json={}, headers={"Origin": app.state.settings.allowed_origins[0]})
        assert hp.status_code == 200, hp.text
        assert "epochs" in hp.text and "learning_rate" in hp.text
        legacy_hp = admin.post(root + "data/plugin/hparams/experiment", content=b"{}",
                               headers={"Origin": app.state.settings.allowed_origins[0],
                                        "Content-Type": "text/plain"})
        assert legacy_hp.status_code == 200 and "epochs" in legacy_hp.text
        h = wait_response(admin, root + "data/plugin/histograms/tags",
                          lambda r: "parameters/weight/conv.weight" in r.text)
        assert "parameters/gradient/conv.weight" in h.text
        post = admin.post(root + "data/plugin/scalars/scalars_multirun",
                          data={"runs": run, "tag": "loss/train"},
                          headers={"Origin": app.state.settings.allowed_origins[0]})
        assert post.status_code == 200, post.text
        assert admin.post(root + "data/plugin/scalars/scalars_multirun",
                          data={"runs": run, "tag": "loss/train"},
                          headers={"Origin": "https://outside.invalid"}).status_code == 403
        assert admin.post(root + "index.html", data={"x": "1"},
                          headers={"Origin": app.state.settings.allowed_origins[0]}).status_code == 405
        assert admin.get(root + "data/logdir").status_code == 404
        assert admin.get(root + "x%5c..%5cprivate").status_code == 404
        with TestClient(app) as outsider:
            assert outsider.get(root).status_code == 401
            assert outsider.get(root + "data/plugin/scalars/tags").status_code == 401
        other = admin.post("/api/v1/workspaces", json={"name": "隔离 TensorBoard 空间"}).json()["data"]["id"]
        assert admin.get(root.replace(workspace, other)).status_code == 404

        group = create_group(admin, name="TensorBoard 只读组")
        user = create_user(admin, account="tbviewer", group_id=group["id"])
        assert admin.post(base + "/members", json={"user_id": user["id"], "role": "viewer"}).status_code == 200
        inspector = TestClient(app)
        login(inspector, "tbviewer")
        assert inspector.get(root + "data/plugin/scalars/tags").status_code == 200
        assert admin.post(base + f"/members/{user['id']}/remove").status_code == 200
        assert inspector.get(root + "data/plugin/scalars/tags").status_code == 404

        # Append a later real Worker receipt; official program polls the same
        # eventfile. Repeated reads must not replay the first event.
        assert worker.post(events, json={"events": [
            event(4, "metric", {"epoch": 2, "step": 6, "loss": .3}),
        ]}).status_code == 200
        rows = wait_response(admin, query, lambda r: len(r.json()) == 2).json()
        assert [row[1] for row in rows] == [3, 6]
        time.sleep(1.1)
        assert len(admin.get(query).json()) == 2
        assert admin.get(base + f"/jobs/{job['id']}").json()["data"]["status"] == "running"
        pool = app.state.tensorboard_pool
        slot = pool.viewers[(workspace, job["id"])]
        assert slot.count == 3 and slot.cursor == 4
        with pool.lock:
            slot.touched = time.monotonic() - viewer_module.IDLE_SECONDS - 1
            pool._expire()
        assert slot.process.poll() is not None and not slot.path.exists() and not pool.viewers
        assert admin.get(base + f"/jobs/{job['id']}").json()["data"]["status"] == "running"
        # Completed historical job reopens with original historical points and
        # correct native HParams termination metadata, not "still running".
        assert worker.post(f"/api/worker/v1/executions/{execution}/finish", json={"status": "failed"}).status_code == 200
        assert admin.get(root).status_code == 200
        reopened = pool.viewers[(workspace, job["id"])]
        from tensorboard.backend.event_processing.event_accumulator import EventAccumulator
        from tensorboard.plugins.hparams import metadata, api_pb2
        accumulator = EventAccumulator(str(reopened.eventfile)).Reload()
        status = metadata.parse_session_end_info_plugin_data(
            accumulator.SummaryMetadata(metadata.SESSION_END_INFO_TAG).plugin_data.content)
        assert status.status == api_pb2.STATUS_FAILURE and reopened.finalized


def test_tensorboard_resource_limits_and_empty_history(app, admin, workspace, monkeypatch):
    base, payload = prepare(app, admin, workspace)
    # Draft has no metrics; official application still opens an honest empty view.
    first = admin.post(base + "/jobs", json=payload).json()["data"]
    second = admin.post(base + "/jobs", json={**payload, "name": "另一个训练"}).json()["data"]
    root = lambda item: base + f"/jobs/{item['id']}/tensorboard/view/"
    monkeypatch.setattr(viewer_module, "MAX_INSTANCES", 1)
    assert admin.get(root(first)).status_code == 200
    assert admin.get(root(first) + "data/runs").json() == []
    assert admin.get(root(second)).status_code == 503
    assert admin.get(root(second)).json()["error"]["code"] == "TENSORBOARD_BUSY"
    pool = app.state.tensorboard_pool
    slot = pool.viewers[(workspace, first["id"])]
    pool.close()
    assert slot.process.poll() is not None and not slot.path.exists()
    # Re-open after cleanup, including a fresh different log directory.
    assert admin.get(root(second)).status_code == 200
    assert not (workspace, first["id"]) in pool.viewers
    assert admin.get(root(second) + "data/runs").json() == []
