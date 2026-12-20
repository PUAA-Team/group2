"""训练助手选择真实连接的路径，仅替换最后一跳 HTTP 传输。"""
import json

from fastapi.testclient import TestClient

from conftest import create_user, login
from model_platform.administration_models import ModelConnection
from model_platform.operations_runner import run_assistant
from model_platform.services.model_connections import secret_path
from test_assistants import authorize, connection, preview, queue
from test_model_connections import response_provider


PERSONAL = {"model": "my-chat", "endpoint": "https://provider.example/v1",
            "secret": "test-personal-secret", "revision": 0}
ASK = {"purpose": "agent", "question": "查看失败任务"}


def test_choose_default_and_personal_transport(app, admin, workspace, monkeypatch):
    base = f"/api/v1/workspaces/{workspace}"
    first, second = connection(admin), connection(admin)
    authorize(admin, base, first, scopes=["agent"])
    options = base + "/assistant-options"
    assert admin.get(options).json()["data"]["agent_default_id"] == first
    assert admin.post(base + "/personal-agent", json=PERSONAL).status_code == 403
    authorize(admin, base, first, connection_ids=[first, second], scopes=["agent"],
              agent_default_id=second, allow_personal_agent=True)
    assert admin.get(options).json()["data"]["agent_default_id"] == second
    calls = []
    output = json.dumps({"answer": "查询失败任务", "tool": "failed"})
    response_provider(monkeypatch, {"choices": [{"message": {"content": output}}]}, calls)
    shared = admin.post(base + "/assistant-requests", json=ASK).json()["data"]
    assert shared["connection_id"] == second and not calls
    queue(admin, base, shared)
    assert run_assistant(app.state.sessions, app.state.settings)
    assert calls[0]["model"] == "test"
    saved = admin.post(base + "/personal-agent", json=PERSONAL)
    assert saved.status_code == 200 and PERSONAL["secret"] not in saved.text
    own = saved.json()["data"]
    view = admin.get(options)
    assert view.json()["data"]["personal_agent"] == own and PERSONAL["secret"] not in view.text
    assert own["id"] not in [item["id"] for item in view.json()["data"]["connections"]]
    private = preview(admin, base, own["id"], **ASK)
    assert private["preview"]["connection"]["endpoint"] == PERSONAL["endpoint"]
    assert PERSONAL["secret"] not in json.dumps(private)
    queue(admin, base, private)
    assert run_assistant(app.state.sessions, app.state.settings)
    assert calls[1]["model"] == PERSONAL["model"]
    assert json.loads(calls[1]["messages"][1]["content"]) == {"question": ASK["question"]}
    assert admin.get(base + "/assistant-requests/" + private["id"]).json()["data"]["status"] == "succeeded"


def test_personal_isolation_and_scope(app, admin, workspace):
    base = f"/api/v1/workspaces/{workspace}"
    shared = connection(admin)
    authorize(admin, base, shared, scopes=["agent"], allow_personal_agent=True)
    user = create_user(admin, group_id=admin.get("/api/v1/auth/session").json()["data"]["user"]["group_id"])
    assert admin.post(base + "/members", json={"user_id": user["id"], "role": "editor"}).is_success
    other = admin.post("/api/v1/workspaces", json={"name": "其他空间"}).json()["data"]["id"]
    second = f"/api/v1/workspaces/{other}"
    authorize(admin, second, shared, connection_ids=[], scopes=["agent"], allow_personal_agent=True)
    own = admin.post(base + "/personal-agent", json=PERSONAL).json()["data"]
    body = {**ASK, "connection_id": own["id"]}
    assert admin.post(second + "/assistant-requests", json=body).status_code == 403
    assert admin.post(second + "/assistant-requests", json=ASK).status_code == 409
    assert admin.post(second + "/personal-agent", json=PERSONAL).is_success
    with TestClient(app) as member:
        login(member, "member")
        assert member.get(base + "/assistant-options").json()["data"]["personal_agent"] == {"revision": 0}
        assert member.post(base + "/assistant-requests", json=body).status_code == 403
        assert member.post(base + "/personal-agent", json=PERSONAL).json()["data"]["id"] != own["id"]
    platform = "/api/v1/admin/model-connections"
    assert own["id"] not in admin.get(platform).text
    assert admin.post(platform + "/" + own["id"] + "/test").status_code == 404
    assert admin.patch(platform + "/" + own["id"], headers={"If-Match": "1"},
                       json={"name": "X", "endpoint": PERSONAL["endpoint"], "model": "x"}).status_code == 404
    assert admin.post(base + "/assistant-policy", json={"revision": 1, "connection_ids": [own["id"]]}).status_code == 422


def test_change_remove_and_revoke(app, admin, workspace, monkeypatch):
    base = f"/api/v1/workspaces/{workspace}"
    shared = connection(admin)
    authorize(admin, base, shared, scopes=["agent"], allow_personal_agent=True)
    url = base + "/personal-agent"
    for endpoint in ["http://example.org", "https://bad:99999", "https://user:password@example.org"]:
        assert admin.post(url, json={**PERSONAL, "endpoint": endpoint}).status_code == 422
    own = admin.post(url, json=PERSONAL).json()["data"]
    assert admin.post(url, json=PERSONAL).status_code == 412
    with app.state.sessions() as db:
        key = secret_path(app.state.settings, db.get(ModelConnection, own["id"]).secret_ref)
        assert key.exists()
    item = preview(admin, base, own["id"], **ASK)
    assert admin.post(url, json={**PERSONAL, "secret": None, "revision": 1}).status_code == 422
    assert admin.post(url, json={**PERSONAL, "secret": "rotated", "revision": 1}).is_success
    assert not key.exists()
    confirm = base + "/assistant-requests/" + item["id"] + "/confirm"
    assert admin.post(confirm, json={"input_digest": item["input_digest"]}).status_code == 409
    current = preview(admin, base, own["id"], **ASK)
    queue(admin, base, current)
    authorize(admin, base, shared, scopes=["agent"], allow_personal_agent=False)
    calls = []
    response_provider(monkeypatch, {}, calls)
    assert run_assistant(app.state.sessions, app.state.settings) and not calls
    assert admin.post(url + "/remove", headers={"If-Match": "1"}).status_code == 412
    assert admin.post(url + "/remove", headers={"If-Match": "2"}).json()["data"] == {"revision": 3}
    with app.state.sessions() as db:
        row = db.get(ModelConnection, own["id"])
        assert not row.active and not row.secret_ref and not row.endpoint
    authorize(admin, base, shared, scopes=["agent"], allow_personal_agent=True)
    assert admin.post(base + "/assistant-requests", json={**ASK, "connection_id": own["id"]}).status_code == 409
    assert admin.post(url, json={**PERSONAL, "revision": 3}).is_success
