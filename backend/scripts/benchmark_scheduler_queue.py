"""隔离环境下的超长调度队列基准。

用法示例：
  python backend/scripts/benchmark_scheduler_queue.py --scenario incompatible --jobs 10000
  python backend/scripts/benchmark_scheduler_queue.py --scenario blocked --jobs 10000 --database-url postgresql+psycopg://...

未指定 --database-url 时使用临时 SQLite；指定 PostgreSQL 时应传入一个空测试数据库。
脚本使用后端测试夹具构造最小合法任务，不连接生产站点，不修改运行时业务数据库。
"""
from contextlib import ExitStack
import argparse
from datetime import timedelta
import json
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT.parent / "worker/src"))

from fastapi.testclient import TestClient
from sqlalchemy import event, insert, select

from conftest import PASSWORD, create_user, login
from model_platform.cli import bootstrap_admin, migrate
from model_platform.config import Settings
from model_platform.database import utcnow
from model_platform.job_models import Job
from model_platform.main import create_app
from test_device_purposes import attach, claim, data
from test_jobs import prepare, submit


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", choices=["incompatible", "blocked"], required=True)
    parser.add_argument("--jobs", type=int, required=True)
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--runtime-dir", default=None)
    parser.add_argument("--max-db-statements", type=int)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not 1 <= args.jobs <= 100_000:
        parser.error("--jobs must be 1..100000")
    if args.max_db_statements is not None and args.max_db_statements < 1:
        parser.error("--max-db-statements must be positive")
    return args


def seed_bulk(db, rows, batch=5000):
    started = time.perf_counter()
    for offset in range(0, len(rows), batch):
        db.execute(insert(Job.__table__), rows[offset:offset + batch])
    db.commit()
    return round(time.perf_counter() - started, 3)


def benchmark(args, runtime_dir):
    runtime_dir.mkdir(parents=True, exist_ok=True)
    settings = Settings(runtime_dir=runtime_dir, database_url=args.database_url, max_samples=1000)
    migrate(settings)
    bootstrap_admin(settings, "owner", "测试管理员", PASSWORD)
    app = create_app(settings)
    with ExitStack() as stack:
        admin = stack.enter_context(TestClient(app))
        login(admin)
        workspace = data(admin.post("/api/v1/workspaces", json={"name": "队列性能基准空间"}), 201)["id"]
        base, payload = prepare(app, admin, workspace)
        owner = data(admin.get("/api/v1/auth/session"))["user"]
        blocked_user = None
        if args.scenario == "blocked":
            blocked_user = create_user(admin, account="benchblocked", group_id=owner["group_id"], quota={"concurrent_jobs": 0})
            data(admin.post(base + "/members", json={"user_id": blocked_user["id"], "role": "editor"}))
        tail = submit(admin, base, {**payload, "name": "尾部队列可运行任务"})
        with app.state.sessions() as db:
            template = {column.name: getattr(db.get(Job, tail["id"]), column.name) for column in Job.__table__.columns}
        start = utcnow().replace(microsecond=0) - timedelta(hours=1)
        rows = []
        for index in range(args.jobs):
            row = {**template, "id": f"bench_{args.scenario[:3]}_{index:07d}", "priority": 10, "created_at": start}
            if args.scenario == "incompatible":
                row["device_kind"] = "cuda"
            else:
                row["created_by"] = blocked_user["id"]
            rows.append(row)
        with app.state.sessions() as db:
            seed_seconds = seed_bulk(db, rows)

        worker, _, _ = attach(app, admin, workspace, stack, "基准领取节点")
        statements = {"count": 0}

        def count_statement(*_args):
            statements["count"] += 1

        event.listen(app.state.engine, "before_cursor_execute", count_statement)
        try:
            started = time.perf_counter()
            assignment = claim(worker)
            elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        finally:
            event.remove(app.state.engine, "before_cursor_execute", count_statement)
        result = {
            "scenario": args.scenario,
            "database": "postgresql" if args.database_url and args.database_url.startswith("postgresql") else "sqlite",
            "seeded_jobs": args.jobs,
            "seed_seconds": seed_seconds,
            "claim_ms": elapsed_ms,
            "db_statements": statements["count"],
            "claimed_job": assignment["job_id"] if assignment else None,
            "expected_job": tail["id"],
            "matched": bool(assignment and assignment["job_id"] == tail["id"]),
        }
    app.state.engine.dispose()
    return result


def main():
    args = parse_args()
    with tempfile.TemporaryDirectory(prefix="queue-benchmark-") as temp:
        result = benchmark(args, Path(args.runtime_dir).resolve() if args.runtime_dir else Path(temp))
    result["max_db_statements"] = args.max_db_statements
    result["pass"] = result["matched"] and (
        args.max_db_statements is None or result["db_statements"] <= args.max_db_statements
    )
    report = json.dumps(result, ensure_ascii=False) + "\n"
    print(report, end="")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(report, encoding="utf-8")
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
