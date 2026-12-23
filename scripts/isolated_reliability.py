"""Live local fixture: no configured database, credentials, network target or Worker."""
from contextlib import contextmanager
from pathlib import Path
import secrets
import socket
import tempfile
from threading import Thread
from time import monotonic, sleep

import httpx
from sqlalchemy import select
import uvicorn

from model_platform.cli import bootstrap_admin, migrate
from model_platform.config import Settings
from model_platform.main import create_app
from model_platform.models import User, UserGroup
from model_platform.permissions import ACTIONS


def checked(response, status=200):
    assert response.status_code == status, (response.request.url.path, response.status_code, status)
    return response.json()


@contextmanager
def fixture():
    with tempfile.TemporaryDirectory(prefix="group2-reliability-") as runtime, socket.socket() as server_socket:
        server_socket.bind(("127.0.0.1", 0))
        origin = f"http://127.0.0.1:{server_socket.getsockname()[1]}"
        settings = Settings(runtime_dir=Path(runtime), database_url=None, secure_cookie=False,
                            allow_browser_setup=False, enable_local_worker=False, hf_proxy_url=None,
                            allowed_origins=(origin,), csrf_secret=secrets.token_hex(32),
                            password_reset_code_minutes=15, worker_credential_days=90)
        migrate(settings)
        password = secrets.token_urlsafe(32)
        bootstrap_admin(settings, "reliability", "合成验收账号", password)
        app = create_app(settings)
        with app.state.sessions() as db:
            actor = db.scalar(select(User).where(User.account == "reliability"))
            group = UserGroup(id="grp_isolated_reliability", name="合成测试组",
                              allow_actions=sorted(ACTIONS), deny_actions=[],
                              quota={"storage_gib": 1, "concurrent_jobs": 8, "gpu_count": 0})
            db.add(group)
            db.flush()
            actor.group_id = group.id
            db.commit()
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False, lifespan="on"))
        thread = Thread(target=server.run, kwargs={"sockets": [server_socket]}, daemon=True)
        thread.start()
        deadline = monotonic() + 15
        try:
            while not server.started:
                if monotonic() >= deadline or not thread.is_alive():
                    raise RuntimeError("临时 HTTP 服务未成功启动")
                sleep(0.02)
            with httpx.Client(base_url=origin, timeout=10, trust_env=False) as client:
                account = {"account": "reliability", "password": password}
                checked(client.get("/readyz"))
                client.headers["X-CSRF-Token"] = checked(client.post("/api/v1/auth/login",
                                                                   json=account))["data"]["csrf_token"]
                yield client, account, origin
        finally:
            server.should_exit = True
            thread.join(timeout=5)
            app.state.engine.dispose()


def workspace(client, name):
    return checked(client.post("/api/v1/workspaces", json={"name": name}), 201)["data"]["id"]


def seeded_training(client, workspace_id, count=1):
    base = f"/api/v1/workspaces/{workspace_id}"
    checked(client.post(base + "/presets", json={"task_types": ["text_classification"]}))
    choices = checked(client.get(base + "/job-options"))["data"]
    for index in range(count):
        checked(client.post(base + "/jobs", json={
            "name": f"合成训练 {index:03}", "model_version_id": choices["models"][0]["id"],
            "dataset_version_id": choices["datasets"][0]["id"], "config": {"epochs": 1},
        }), 201)
    return base
