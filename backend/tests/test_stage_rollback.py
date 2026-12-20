"""Run only against a new, disposable Compose project."""
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

import httpx
import pytest
import sqlalchemy as sa
from alembic.script import ScriptDirectory

from conftest import PASSWORD
from model_platform.cli import alembic_config
from model_platform.database import make_engine
from test_database_migrations import seed_history
from test_pg_backup_drill import SERVER, snapshot

OLD = "a678db8"
COMPOSE = """
x-app: &app
  image: local/mt-stage:${STAGE_REV:?}
  pull_policy: never
  user: "${STAGE_USER:?}"
  environment:
    MT_DATABASE_PASSWORD: ${MT_DATABASE_PASSWORD}
    MT_SECURE_COOKIE: "0"
    MT_ENABLE_LOCAL_WORKER: "0"
  volumes: ["../../../runtime/app:/runtime"]
  cap_drop: [ALL]
  read_only: true
  security_opt: [no-new-privileges:true]
services:
  db:
    image: postgres:17-bookworm
    tmpfs: [/var/lib/postgresql/data]
    ports: ["127.0.0.1::5432"]
    environment:
      POSTGRES_USER: postgres
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}
      MT_DATABASE_PASSWORD: ${MT_DATABASE_PASSWORD}
    healthcheck:
      test: [CMD-SHELL, "pg_isready -h 127.0.0.1 -U postgres"]
      interval: 1s
      retries: 40
  migrate:
    <<: *app
    command: [migrate]
  api:
    <<: *app
    command: [serve]
    healthcheck:
      test: [CMD, python, -c, "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/readyz', timeout=3)"]
      interval: 2s
      retries: 20
  operations:
    <<: *app
    command: [operations]
    depends_on:
      api: {condition: service_healthy}
  gateway:
    image: nginx:1.30.8-alpine
    ports: ["127.0.0.1::8080"]
    volumes: ["./http.conf:/etc/nginx/conf.d/default.conf:ro"]
    depends_on:
      api: {condition: service_healthy}
    healthcheck:
      test: [CMD, wget, -q, -T, "3", -O, /dev/null, "http://127.0.0.1:8080/readyz"]
      interval: 2s
      retries: 20
"""


@pytest.mark.skipif(os.getenv("RUN_STAGE_ROLLBACK") != "1", reason="local Docker drill only")
def test_release_rollback(tmp_path, monkeypatch):
    with TemporaryDirectory(dir=tmp_path) as folder:
        drill(Path(folder), monkeypatch)


def drill(root, monkeypatch):
    new = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=SERVER, text=True,
    ).strip()[:7]
    expected_schema = {
        OLD: "0016_password_reset",
        new: ScriptDirectory.from_config(alembic_config(None)).get_current_head(),
    }
    for key in list(os.environ):
        if key.startswith(("MT_", "COMPOSE_", "DOCKER_", "PG")):
            monkeypatch.delenv(key)
    project = "stage" + secrets.token_hex(8)
    print("Compose project", project)
    password = secrets.token_hex(24)
    monkeypatch.setenv("COMPOSE_PROJECT_NAME", project)
    monkeypatch.setenv("DOCKER_CONTEXT", "desktop-linux" if os.name == "nt" else "default")
    # Linux bind mounts retain the host UID/GID. Keep the application unprivileged.
    user = "10001:10001" if os.name == "nt" else f"{os.getuid()}:{os.getgid()}"
    monkeypatch.setenv("STAGE_USER", user)
    monkeypatch.setenv("POSTGRES_PASSWORD", secrets.token_hex(24))
    monkeypatch.setenv("MT_DATABASE_PASSWORD", password)
    monkeypatch.setenv("STAGE_REV", OLD)
    monkeypatch.setenv("MODEL_PLATFORM_PYTHON", Path(sys.executable).as_posix())
    deploy = root / "current/deploy/server"
    deploy.mkdir(parents=True)
    storage = root / "runtime/app/storage"
    storage.mkdir(parents=True)
    (deploy / ".env").touch()
    (deploy / "compose.yaml").write_text(COMPOSE, encoding="utf-8")
    shutil.copyfile(SERVER / "nginx-http.conf.template", deploy / "http.conf")
    bash = Path(shutil.which("git")).parents[1] / "bin/bash.exe" if os.name == "nt" else "bash"

    def compose(*args, **kwargs):
        return subprocess.check_output(["docker", "compose", "-f", deploy / "compose.yaml",
                                        *args], cwd=root, timeout=120, **kwargs).decode().strip()

    def script(name, *args):
        subprocess.run([bash, (SERVER / name).as_posix(), "--root", ".", *args],
                       cwd=root, check=True, timeout=240)

    def start(*services):
        compose("up", "-d", "--wait", "--wait-timeout", "60", *services)

    def smoke(rev):
        for service in ("api", "operations"):
            cid = compose("ps", "-q", service)
            assert cid
            state = subprocess.check_output(["docker", "inspect", "-f",
                '{{.State.Running}} {{.RestartCount}} {{index .Config.Labels "org.opencontainers.image.revision"}}',
                cid], text=True)
            assert state.startswith("true 0 " + rev), state
        addr = compose("port", "gateway", "8080")
        with httpx.Client(base_url="http://" + addr, trust_env=False, timeout=10) as client:
            assert client.get("/healthz").status_code == 200
            assert client.get("/readyz").json()["data"]["schema"] == expected_schema[rev]
            page = client.get("/")
            assert page.status_code == 200 and "<html" in page.text.lower()
            assert client.post("/api/v1/auth/login", json={
                "account": "owner", "password": PASSWORD}).status_code == 200
            job = client.get("/api/v1/workspaces/w/jobs/j")
            assert job.status_code == 200 and job.json()["data"]["config"]["epochs"] == 2
        print(rev, expected_schema[rev], "gateway, health, login, job, operations OK")
        return page.content

    def structure():
        inspector = sa.inspect(engine)
        return {name: [c["name"] for c in inspector.get_columns(name)]
                for name in inspector.get_table_names(schema="public")}

    engine = None
    try:
        start("db")
        compose("exec", "-T", "db", "sh", "-s",
                input=(SERVER / "init-database.sh").read_text(encoding="utf-8").encode())
        port = compose("port", "db", "5432").split(":")[-1]
        engine = make_engine(f"postgresql+psycopg://model_platform:{password}@127.0.0.1:{port}/model_platform")
        compose("run", "--rm", "migrate")
        with engine.begin() as conn:
            assert conn.dialect.server_version_info[0] == 17
            seed_history(conn)
        sample = storage / "sample.csv"
        sample.write_bytes(b"text,label\nhello,1\n")
        start("api", "operations", "gateway")
        original = smoke(OLD)
        compose("stop", "gateway", "operations", "api")
        before, schema = snapshot(engine), structure()
        files = {p.relative_to(storage): p.read_bytes() for p in storage.rglob("*") if p.is_file()}
        script("backup.sh")
        backup, = (root / "backups").iterdir()
        monkeypatch.setenv("STAGE_REV", new)
        compose("run", "--rm", "migrate")
        migrated = structure()
        assert "workspace_budgets" in migrated
        assert {"preempted_by", "gpu_count", "mock"} <= set(migrated["jobs"])
        start("api", "operations", "gateway")
        assert smoke(new) != original
        with engine.begin() as conn:
            conn.exec_driver_sql("UPDATE workspaces SET name='post-upgrade'")
        sample.write_bytes(b"post-upgrade")
        # Quiesce all writers, preserve the newer database, restore into a clean one.
        started = monotonic()
        compose("stop", "gateway", "operations", "api")
        engine.dispose()
        compose("exec", "-T", "db", "psql", "-U", "postgres", "-v", "ON_ERROR_STOP=1",
                "-c", "ALTER DATABASE model_platform RENAME TO retained_current")
        monkeypatch.setenv("STAGE_REV", OLD)
        script("restore.sh", "--backup-dir", backup.relative_to(root).as_posix(), "--yes")
        assert structure() == schema
        assert snapshot(engine) == before
        assert {p.relative_to(storage): p.read_bytes() for p in storage.rglob("*") if p.is_file()} == files
        compose("up", "-d", "--force-recreate", "--no-deps", "--wait",
                "--wait-timeout", "60", "gateway")
        assert smoke(OLD) == original
        print("rollback seconds", round(monotonic()-started, 2), "tables", len(schema),
              "rows", sum(map(len, before.values())), "files", len(files))
    except Exception:
        print(compose("logs", "--tail", "12", "api", "operations", "gateway"))
        raise
    finally:
        if engine is not None:
            engine.dispose()
        compose("down", "--volumes", "--timeout", "5")
