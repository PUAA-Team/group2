"""显式启用的 PostgreSQL 17 备份恢复演练。仅操作临时 Compose 项目。"""
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from conftest import login
from model_platform.cli import migrate
from model_platform.config import Settings
from model_platform.database import make_engine
from model_platform.main import create_app
from test_database_migrations import seed_history

SERVER = Path(__file__).resolve().parents[2] / "deploy/server"
COMPOSE = """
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
      retries: 30
  api: &observer
    image: postgres:17-bookworm
    entrypoint: ["sleep", "infinity"]
    stop_grace_period: 1s
    volumes:
      - type: bind
        source: ${DRILL_APP_RUNTIME:?}
        target: /runtime
  operations: *observer
"""


def snapshot(engine):
    with engine.connect() as conn:
        tables = sa.inspect(conn).get_table_names(schema="public")
        return {name: sorted(conn.scalars(sa.text(
            f'SELECT row_to_json(t)::text FROM public."{name}" t'
        ))) for name in tables}


@pytest.fixture
def drill_root(tmp_path):
    with TemporaryDirectory(dir=tmp_path) as folder:
        yield Path(folder)


@pytest.mark.skipif(os.getenv("RUN_PG_DRILL") != "1", reason="需要本机 Docker Desktop")
def test_pg_backup_restore(drill_root, monkeypatch):
    for key in list(os.environ):
        if key.startswith(("MT_", "COMPOSE_", "DOCKER_", "PG")):
            monkeypatch.delenv(key)
    project = "drill" + secrets.token_hex(8)
    password = secrets.token_hex(24)
    monkeypatch.setenv("COMPOSE_PROJECT_NAME", project)
    monkeypatch.setenv("DOCKER_CONTEXT", "desktop-linux" if os.name == "nt" else "default")
    monkeypatch.setenv("POSTGRES_PASSWORD", secrets.token_hex(24))
    monkeypatch.setenv("MT_DATABASE_PASSWORD", password)
    git = Path(shutil.which("git"))
    bash = git.parents[1] / "bin/bash.exe" if os.name == "nt" else "bash"
    deploy = drill_root / "current/deploy/server"
    deploy.mkdir(parents=True)
    runtime = drill_root / "custom runtime" / "app"
    runtime.mkdir(parents=True)
    legacy = drill_root / "runtime/app/storage"
    legacy.mkdir(parents=True)
    (legacy / "do-not-touch.txt").write_text("legacy", encoding="utf-8")
    monkeypatch.setenv("DRILL_APP_RUNTIME", runtime.as_posix())
    monkeypatch.setenv("MODEL_PLATFORM_PYTHON", Path(sys.executable).as_posix())
    (deploy / ".env").touch()
    (deploy / "compose.yaml").write_text(COMPOSE, encoding="utf-8")

    def compose(*args, **kwargs):
        return subprocess.check_output(["docker", "compose", "-f", deploy / "compose.yaml",
                                        *args], cwd=drill_root, **kwargs).decode().strip()

    def script(name, *args, check=True):
        path = SERVER / name
        return subprocess.run([bash, path.as_posix(), "--root", ".", *args],
                              cwd=drill_root, check=check)

    def app_settings():
        port = compose("port", "db", "5432").split(":")[-1]
        return Settings(runtime_dir=runtime, database_url=(
            f"postgresql+psycopg://model_platform:{password}@127.0.0.1:{port}/model_platform"))

    try:
        compose("up", "-d", "--wait", "--wait-timeout", "60")
        compose("exec", "-T", "db", "sh", "-s",
                input=(SERVER / "init-database.sh").read_text(encoding="utf-8").encode())
        settings = app_settings()
        migrate(settings)
        engine = make_engine(settings.db_url)
        with engine.begin() as conn:
            assert conn.dialect.server_version_info[0] == 17
            seed_history(conn)
        before = snapshot(engine)
        print(project, "tables:", len(before), "rows:", sum(map(len, before.values())))
        storage = settings.runtime_dir / "storage"
        (storage / "nested").mkdir(parents=True)
        files = {"sample.csv": b"text,label\nhello,1\n", "nested/model.bin": secrets.token_bytes(4096)}
        for path, data in files.items():
            (storage / path).write_bytes(data)
        script("backup.sh")
        backup, = (drill_root / "backups").iterdir()
        manifest = json.loads((backup / "backup.json").read_text())
        dump = (backup / "database.dump").read_bytes()
        assert manifest["dump_sha256"] == sha256(dump).hexdigest()
        assert manifest["dump_bytes"] == len(dump)
        print("storage_files:", manifest["storage_files"], "dump bytes:", len(dump))
        assert manifest["storage_files"] == len(files)
        assert (backup / "storage.tar.gz").is_file()
        args = ("--backup-dir", backup.relative_to(drill_root).as_posix(), "--yes")
        # 损坏的 dump 应在停服前被拒绝。
        (backup / "database.dump").write_bytes(dump[:-1])
        assert script("restore.sh", *args, check=False).returncode != 0
        assert set(compose("ps", "--services", "--status", "running").split()) == {"api", "db", "operations"}
        (backup / "database.dump").write_bytes(dump)
        with engine.begin() as conn:
            conn.execute(sa.text("DELETE FROM jobs"))
            conn.execute(sa.text("UPDATE workspaces SET name='damaged'"))
        assert snapshot(engine)["jobs"] == []
        engine.dispose()
        (storage / "sample.csv").unlink()
        (storage / "nested/model.bin").write_bytes(b"damaged")
        script("restore.sh", *args)
        assert snapshot(engine) == before
        assert {p.relative_to(storage).as_posix(): p.read_bytes()
                for p in storage.rglob("*") if p.is_file()} == files
        assert (legacy / "do-not-touch.txt").read_text(encoding="utf-8") == "legacy"
        assert set(compose("ps", "--services", "--status", "running").split()) == {"api", "db", "operations"}
        app = create_app(settings)
        try:
            with TestClient(app) as client:
                assert client.get("/readyz").status_code == 200
                assert login(client).status_code == 200
                assert client.get("/api/v1/workspaces/w/jobs/j").status_code == 200
        finally:
            app.state.engine.dispose()
            engine.dispose()
        # 重建本次项目的 tmpfs 数据库，不运行 init-database.sh。
        compose("up", "-d", "--force-recreate", "--wait", "--wait-timeout", "60", "db")
        assert compose("exec", "-T", "db", "psql", "-U", "postgres", "-Atc",
                       "SELECT count(*) FROM pg_roles WHERE rolname='model_platform'") == "0"
        script("restore.sh", *args)
        fresh = make_engine(app_settings().db_url)
        try:
            assert snapshot(fresh) == before
        finally:
            fresh.dispose()
    finally:
        compose("down", "--volumes", "--timeout", "2")
