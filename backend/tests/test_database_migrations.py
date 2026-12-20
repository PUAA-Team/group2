"""用真实历史表结构验证迁移，禁止连接开发库。"""
from datetime import datetime
import os
from pathlib import Path
import secrets
import subprocess
import time
import warnings

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient

from conftest import PASSWORD, login
from model_platform.cli import alembic_config, migrate
from model_platform.config import Settings
from model_platform.database import Base, make_engine
from model_platform.main import create_app
from model_platform.security import hash_password

OLD = "0016_password_reset"
# 0017 实测缺失的非唯一单列索引。修复后删除对应项，不自动接受新差异。
INDEX_DEBT = {
    "annotation_batches", "annotation_results", "assistant_adoptions",
    "assistant_requests", "data_operations", "model_connections",
    "password_reset_codes", "platform_settings", "user_invitations",
    "workspace_ai_policies", "workspace_invites", "workspace_join_requests",
}


@pytest.fixture(scope="module")
def postgres17():
    """只使用本次启动的容器，不接受外部连接串。"""
    password = secrets.token_hex(24)
    docker = ["docker", "--context", "desktop-linux" if os.name == "nt" else "default"]
    container = subprocess.check_output([
        *docker, "run", "--rm", "-d",
        "--tmpfs", "/var/lib/postgresql/data", "-p", "127.0.0.1::5432",
        "-e", "POSTGRES_PASSWORD", "-e", "POSTGRES_USER=postgres",
        "-e", "MT_DATABASE_PASSWORD", "postgres:17-bookworm",
    ], env={**os.environ, "POSTGRES_PASSWORD": secrets.token_hex(24),
            "MT_DATABASE_PASSWORD": password}, text=True).strip()
    try:
        port = subprocess.check_output(
            [*docker, "port", container, "5432/tcp"], text=True
        ).strip().split(":")[-1]
        deadline = time.monotonic() + 60
        while subprocess.run([*docker, "exec", container, "pg_isready", "-q",
                              "-h", "127.0.0.1", "-U", "postgres"]).returncode:
            if time.monotonic() > deadline:
                pytest.fail("PostgreSQL 17 启动超时")
            time.sleep(0.5)
        init = Path(__file__).resolve().parents[2] / "deploy/server/init-database.sh"
        subprocess.run([*docker, "exec", "-i", container, "sh", "-s"],
                       input=init.read_text(encoding="utf-8").encode(), check=True)
        yield docker, container, f"postgresql+psycopg://model_platform:{password}@127.0.0.1:{port}"
    finally:
        subprocess.run([*docker, "rm", "-f", container], check=True)


@pytest.fixture
def isolated(tmp_path, monkeypatch, request):
    for key in list(os.environ):
        if key.startswith("MT_"):
            monkeypatch.delenv(key)
    url = None
    if os.getenv("TEST_POSTGRES17") == "1":
        docker, container, base = request.getfixturevalue("postgres17")
        database = "migration_" + secrets.token_hex(6)
        subprocess.run([*docker, "exec", container, "createdb", "-U", "postgres",
                        "-O", "model_platform", database], check=True)
        url = f"{base}/{database}"
    settings = Settings(runtime_dir=tmp_path, database_url=url)
    engine = make_engine(settings.db_url)
    try:
        if url:
            with engine.connect() as conn:
                version = conn.exec_driver_sql("SHOW server_version").scalar_one()
                assert version.startswith("17."), version
                assert conn.exec_driver_sql(
                    "SELECT rolname, rolsuper, rolcreatedb, rolcreaterole "
                    "FROM pg_roles WHERE rolname = current_user"
                ).one() == ("model_platform", False, False, False)
                print(f"PostgreSQL {version}, database={database}")
        yield settings, engine
    finally:
        engine.dispose()


def test_single_migration_chain():
    scripts = ScriptDirectory.from_config(alembic_config(None))
    assert scripts.get_bases() == ["0001_m1"]
    assert len(scripts.get_heads()) == 1, scripts.get_heads()
    revisions = list(scripts.walk_revisions())
    assert OLD in {rev.revision for rev in revisions}
    for newer, older in zip(revisions, revisions[1:]):
        assert newer.down_revision == older.revision


def seed_history(conn):
    # 反射旧表，避免用当前 ORM 向旧库写入尚不存在的字段。
    metadata = sa.MetaData()
    metadata.reflect(conn)
    tables = metadata.tables
    common = dict(created_at=datetime(2025, 1, 2, 3, 4, 5), revision=3)
    task = "text_classification"

    def insert(table, **values):
        conn.execute(tables[table].insert().values(**values))

    insert("users", id="u", account="owner", display_name="历史用户",
           password_hash=hash_password(PASSWORD), active=True, is_admin=True,
           allow_actions=[], deny_actions=[], quota={}, **common)
    insert("workspaces", id="w", name="历史空间", owner_id="u", **common)
    insert("memberships", workspace_id="w", user_id="u", role="editor")
    insert("datasets", id="d", workspace_id="w", name="历史数据", task_type=task,
           description="迁移样例", **common)
    insert("dataset_versions", id="dv", dataset_id="d", number=1, format="csv",
           storage_key="sample.csv", filename="sample.csv", sha256="a" * 64,
           size_bytes=42, sample_count=2, status="ready", created_at=common["created_at"])
    insert("models", id="m", workspace_id="w", name="历史模型", task_type=task,
           trainer_id="sample", source_ref="local", description="", **common)
    insert("model_versions", id="mv", model_id="m", version="1", source_ref="local",
           status="registered", created_by="u", created_at=common["created_at"])
    insert("jobs", id="j", workspace_id="w", created_by="u", name="历史训练",
           kind="train", status="draft", model_version_id="mv", dataset_version_id="dv",
           device_kind="cpu", min_memory_mb=0, priority=0, config={"epochs": 2},
           snapshot={}, result={}, **common)
    return {name: sa.select(tables[name]) for name in (
        "users", "workspaces", "memberships", "datasets", "dataset_versions",
        "models", "model_versions", "jobs",
    )}


def test_upgrade_existing_database(isolated):
    settings, engine = isolated
    with engine.begin() as conn:
        command.upgrade(alembic_config(conn), OLD)
        assert MigrationContext.configure(conn).get_current_revision() == OLD
        queries = seed_history(conn)
        before = {name: conn.execute(query).one() for name, query in queries.items()}

    app = create_app(settings)
    try:
        with TestClient(app) as client:
            assert client.get("/readyz").status_code == 503
        for attempt in range(2):
            migrate(settings)
            with engine.begin() as conn:
                for name, query in queries.items():
                    assert conn.execute(query).one() == before[name], name
                if conn.dialect.name == "sqlite":
                    assert conn.exec_driver_sql("PRAGMA foreign_key_check").all() == []
                else:
                    conn.exec_driver_sql("SET CONSTRAINTS ALL IMMEDIATE")
                    assert not conn.exec_driver_sql(
                        "SELECT conname FROM pg_constraint WHERE contype='f' AND NOT convalidated"
                    ).all()
                assert sa.inspect(conn).has_table("workspace_budgets")
                members = sa.Table("memberships", sa.MetaData(), autoload_with=conn)
                quota = conn.scalar(sa.select(members.c.quota))
                if attempt == 0:
                    assert quota is None
                    conn.execute(members.update().values(quota={"gpu_count": 1}))
                else:
                    assert quota == {"gpu_count": 1}
        with TestClient(app) as client:
            assert client.get("/readyz").status_code == 200
            assert login(client).status_code == 200
            for path, expected in [("/workspaces", "w"), ("/workspaces/w/datasets", "d")]:
                response = client.get("/api/v1" + path)
                assert response.status_code == 200, response.text
                assert expected in [item["id"] for item in response.json()["data"]]
            job = client.get("/api/v1/workspaces/w/jobs/j")
            assert job.status_code == 200, job.text
            assert job.json()["data"]["config"]["epochs"] == 2
    finally:
        app.state.engine.dispose()


def check_schema(conn, metadata, strict=False):
    context = MigrationContext.configure(conn, opts={"compare_type": True})
    missing_indexes = set()
    unexpected = []
    inspector = sa.inspect(conn)
    # Alembic 自动比对不会可靠地报告独立的主键变化。
    for name in set(inspector.get_table_names()).intersection(metadata.tables):
        actual = inspector.get_pk_constraint(name)["constrained_columns"]
        expected = metadata.tables[name].primary_key.columns.keys()
        if actual != expected:
            unexpected.append(f"{name} 主键: 数据库 {actual}, ORM {expected}")
    for diff in compare_metadata(context, metadata):
        if diff[0] == "add_index":
            index = diff[1]
            table = index.table.name
            if (table in INDEX_DEBT and index.name == f"ix_{table}_created_at"
                    and not index.unique and index.columns.keys() == ["created_at"]):
                missing_indexes.add(index.name)
                continue
        if diff[0] == "add_constraint":
            constraint = diff[1]
            if (isinstance(constraint, sa.UniqueConstraint)
                    and constraint.table.name == "compute_devices"
                    and constraint.name == "uq_compute_devices_node_hardware"
                    and constraint.columns.keys() == ["node_id", "hardware_id"]
                    and any(u["column_names"] == constraint.columns.keys()
                            for u in inspector.get_unique_constraints("compute_devices"))):
                continue  # SQLite 0014 使用未命名的等价联合唯一约束。
        unexpected.append(str(diff))
    if missing_indexes:
        message = "0017 已知缺失索引: " + ", ".join(sorted(missing_indexes))
        if strict:
            unexpected.append(message)
        else:
            warnings.warn(message, stacklevel=2)
    assert not unexpected, "ORM 与迁移结果不一致，请检查是否漏写迁移脚本：\n" + "\n".join(unexpected)


def test_empty_database_matches_models(isolated):
    settings, engine = isolated
    migrate(settings)
    with engine.connect() as conn:
        head = ScriptDirectory.from_config(alembic_config(conn)).get_current_head()
        assert MigrationContext.configure(conn).get_current_revision() == head
        check_schema(conn, Base.metadata, strict=os.getenv("STRICT_MIGRATIONS") == "1")


def test_detects_unmigrated_column(isolated):
    settings, engine = isolated
    migrate(settings)
    with engine.connect() as conn:
        copy = sa.MetaData()
        for table in Base.metadata.tables.values():
            table.to_metadata(copy)
        copy.tables["users"].append_column(sa.Column("unmigrated_field", sa.String(30)))
        with pytest.raises(AssertionError, match="add_column.*users.*unmigrated_field"):
            check_schema(conn, copy)
