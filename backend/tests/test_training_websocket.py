import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from conftest import create_user, login
from test_device_purposes import claim, data
from test_jobs import node_client, prepare, submit

ORIGIN = {"Origin": "http://127.0.0.1:8000"}


def monitor(ws, job, cursor=0):
    return f"/api/v1/workspaces/{ws}/jobs/{job}/monitor?after={cursor}"


def test_live_progress_resumes_via_same_event_cursor_and_finishes(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    job = submit(admin, base, payload)
    with node_client(app, admin, workspace) as worker:
        eid = claim(worker)["execution_id"]
        worker_path = f"/api/worker/v1/executions/{eid}"
        with admin.websocket_connect(monitor(workspace, job["id"]), headers=ORIGIN) as live:
            initial = live.receive_json()
            assert initial["cursor"] == 0 and initial["status"] == "preparing"
            data(worker.post(worker_path + "/events", json={"seq": 1, "type": "started", "payload": {}}))
            first = live.receive_json()
            assert first["status"] == "running" and first["cursor"] == 1
        data(worker.post(worker_path + "/events", json={"seq": 2, "type": "metric", "payload": {"step": 1, "loss": .5}}))
        data(worker.post(worker_path + "/events", json={"seq": 3, "type": "log", "payload": {"message": "训练进行中"}}))
        data(worker.post(worker_path + "/finish", json={"status": "failed", "error": "测试结束"}))
        with admin.websocket_connect(monitor(workspace, job["id"], 1), headers=ORIGIN) as live:
            frame = live.receive_json()
            old = data(admin.get(base + f"/jobs/{job['id']}/events?after=1"))
            assert frame["events"] == old
            assert [event["seq"] for event in frame["events"]] == [2, 3, 4]
            assert frame["cursor"] == 4 and frame["status"] == "failed"
            with pytest.raises(WebSocketDisconnect) as error:
                live.receive_json()
            assert error.value.code == 1000


def test_monitor_uses_existing_session_origin_and_workspace_permissions(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    job = submit(admin, base, payload)
    group = data(admin.get("/api/v1/admin/groups"))[0]
    create_user(admin, group_id=group["id"])
    path = monitor(workspace, job["id"])
    with TestClient(app) as member:
        login(member, "member")
        with pytest.raises(WebSocketDisconnect) as error:
            with member.websocket_connect(path, headers=ORIGIN):
                pytest.fail("member is not in this workspace")
        assert error.value.code == 1008
    with pytest.raises(WebSocketDisconnect) as error:
        with admin.websocket_connect(path, headers={"Origin": "http://localhost:9999"}):
            pytest.fail("private monitoring is limited to configured origins")
    assert error.value.code == 1008
    with TestClient(app) as unsigned:
        with pytest.raises(WebSocketDisconnect) as error:
            with unsigned.websocket_connect(path, headers=ORIGIN):
                pytest.fail("monitoring requires an ordinary valid session")
    assert error.value.code == 1008


def test_live_session_stops_after_permissions_change(app, admin, workspace):
    base, payload = prepare(app, admin, workspace)
    job = submit(admin, base, payload)
    group = data(admin.get("/api/v1/admin/groups"))[0]
    member_user = create_user(admin, group_id=group["id"])
    data(admin.post(base + "/members", json={"user_id": member_user["id"], "role": "viewer"}))
    with TestClient(app) as member:
        login(member, "member")
        with member.websocket_connect(monitor(workspace, job["id"]), headers=ORIGIN) as live:
            assert live.receive_json()["status"] == "queued"
            data(admin.patch(f"/api/v1/admin/users/{member_user['id']}",
                headers={"If-Match": str(member_user["revision"])}, json={"deny_actions": ["training.read"]}))
            with pytest.raises(WebSocketDisconnect) as error:
                live.receive_json()
            assert error.value.code == 1008
