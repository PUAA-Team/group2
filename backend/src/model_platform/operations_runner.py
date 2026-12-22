"""独立CPU数据操作进程；可用 python -m model_platform.operations_runner 启动。"""
from contextlib import contextmanager
import asyncio
import logging
import os
import sqlite3
import time
from threading import Event, Thread

from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from .assistant_models import AssistantRequest
from .config import Settings
from .data_models import DataOperation
from .database import aware, make_engine, make_session_factory, utcnow
from .errors import Problem
from .models import User
from .permissions import workspace_access
from .services.assistant_outputs import normalize
from .services.assistant_requests import revalidate
from .services.common import commit
from .services.data_processors import process_data
from .services.data_samples import read_source, source
from .services.dataset_files import controlled_path, parse_samples
from .services.model_connections import completion
from .services.platform_settings import dataset_limits


class Cancelled(Exception):
    pass


@contextmanager
def exclusive_runner(settings):
    path = settings.runtime_dir / "operations.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            if path.stat().st_size == 0:
                stream.write(b"0")
                stream.flush()
                stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            if os.name == "nt":
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def recover_interrupted(sessions):
    # 仅在已取得进程独占锁后调用；待审核结果不受影响。
    with sessions() as db:
        db.execute(update(DataOperation).where(DataOperation.status == "running").values(
            status="failed", error="数据处理进程中断，请重新创建任务", revision=DataOperation.revision + 1))
        db.execute(update(AssistantRequest).where(AssistantRequest.status == "running").values(
            status="failed", error={"code": "INTERRUPTED", "message": "调用进程中断，请重新生成预览确认"},
            revision=AssistantRequest.revision + 1))
        commit(db)


def run_one(sessions, settings):
    with sessions() as db:
        item = db.scalar(select(DataOperation).where(DataOperation.status == "queued")
                         .order_by(DataOperation.created_at, DataOperation.id).limit(1))
        if item is None:
            return False
        operation_id = item.id
        claimed = db.execute(update(DataOperation).where(DataOperation.id == operation_id,
            DataOperation.status == "queued").values(status="running", progress={"phase": "读取数据", "done": 0},
            revision=DataOperation.revision + 1))
        commit(db)
        if claimed.rowcount != 1:
            return True
    owned_paths = []

    def check(done, total):
        if done % 16 and done != total:
            return
        with sessions() as db:
            changed = db.execute(update(DataOperation).where(DataOperation.id == operation_id,
                DataOperation.status == "running").values(progress={"phase": "处理样本", "done": done, "total": total}))
            commit(db)
            if changed.rowcount != 1:
                raise Cancelled()

    try:
        with sessions() as db:
            item = db.get(DataOperation, operation_id)
            actor = db.get(User, item.created_by)
            if not actor or not actor.active:
                raise Problem(403, "FORBIDDEN", "创建账号已停用")
            workspace_access(db, actor, item.workspace_id, "datasets.write")
            dataset, version = source(db, item.workspace_id, item.version_id)
            from .services.asset_lifecycle import ensure_active
            ensure_active(dataset)
            rows, content = read_source(settings, dataset, version)
            limits = dataset_limits(db, settings)
            task_type, kind, options, workspace_id = dataset.task_type, item.kind, dict(item.options), item.workspace_id
        outputs = process_data(task_type, rows, content, kind, options, check, limits.max_samples)
        candidates = []
        for partition, filename, output in outputs:
            check(len(rows), len(rows))
            if len(output) > limits.max_upload_bytes:
                raise Problem(413, "FILE_TOO_LARGE", "处理结果超过文件上限")
            _, metadata = parse_samples(output, task_type, filename, limits.max_samples)
            key = f"{workspace_id}/operations/{operation_id}/{partition}.{metadata['format']}"
            path = controlled_path(settings, key)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                owned_paths.append(path)
                stream.write(output)
            candidates.append({"partition": partition, "filename": f"{partition}-{filename}", "storage_key": key, **metadata})
        with sessions() as db:
            item = db.get(DataOperation, operation_id)
            actor = db.get(User, item.created_by)
            if not actor or not actor.active:
                raise Problem(403, 'FORBIDDEN', '创建账号已停用')
            workspace_access(db, actor, item.workspace_id, 'datasets.write')
            dataset, _ = source(db, item.workspace_id, item.version_id)
            ensure_active(dataset)
            from .services.budgets import charge_objects
            charge_objects(db, actor, [{'id': f'candidate:{operation_id}:{index}',
                'workspace_id': workspace_id, 'kind': 'candidate', 'object_id': operation_id,
                'storage_key': item['storage_key'], 'size_bytes': item['size_bytes']}
                for index, item in enumerate(candidates)])
            changed = db.execute(update(DataOperation).where(DataOperation.id == operation_id,
                DataOperation.status == "running").values(status="review", candidates=candidates,
                progress={"phase": "待发布", "done": len(rows), "total": len(rows)}, revision=DataOperation.revision + 1))
            if changed.rowcount != 1:
                raise Cancelled()
            commit(db)
        return True
    except Exception as error:
        with sessions() as db:
            db.execute(update(DataOperation).where(DataOperation.id == operation_id,
                DataOperation.status == "running").values(status="failed",
                error=error.message[:400] if isinstance(error, Problem) else "数据处理失败，请检查任务和文件限制",
                revision=DataOperation.revision + 1))
            commit(db)
        for path in owned_paths:
            path.unlink(missing_ok=True)
        if not isinstance(error, (Cancelled, Problem)):
            logging.error("data_operation_failed id=%s type=%s", operation_id, type(error).__name__)
        return True


def assistant_write(sessions, request_id, expected, **values):
    """只重试短事务，不重新执行外部模型请求；释放旧会话再等待。"""
    delay = 0.1
    while True:
        try:
            with sessions() as db:
                changed = db.execute(update(AssistantRequest).where(
                    AssistantRequest.id == request_id, AssistantRequest.status == expected
                ).values(**values, revision=AssistantRequest.revision + 1))
                commit(db)
                return changed.rowcount == 1
        except OperationalError as error:
            code = getattr(error.orig, "sqlite_errorcode", None)
            sqlstate = getattr(error.orig, "sqlstate", None)
            if (not isinstance(code, int) or code & 255 not in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}) and sqlstate not in {"40001", "40P01"}:
                raise
            logging.warning("assistant_status_write_retry id=%s expected=%s", request_id, expected)
            time.sleep(delay)
            delay = min(delay * 2, 2.0)


def run_assistant(sessions, settings):
    """执行一次已确认的智能请求；不持有数据库事务等待模型。"""
    with sessions() as db:
        request_id = db.scalar(select(AssistantRequest.id).where(AssistantRequest.status == "queued")
                               .order_by(AssistantRequest.confirmed_at, AssistantRequest.id).limit(1))
    if request_id is None:
        return False
    if not assistant_write(sessions, request_id, "queued", status="running"):
        return True

    usage = {}
    try:
        with sessions() as db:
            item = db.get(AssistantRequest, request_id)
            if item is None or item.status != "running":
                return True
            actor = db.get(User, item.created_by)
            if not actor or not actor.active:
                raise Problem(403, "FORBIDDEN", "创建账号已停用")
            if aware(item.expires_at) <= utcnow():
                raise Problem(409, "PREVIEW_STALE", "预览已过期，请重新生成")
            # 授权或连接已更改时不发送；关闭读事务后再调用模型。
            _, connection = revalidate(db, actor, item, settings)
            messages, max_tokens, purpose, binding = item.messages, item.max_tokens, item.purpose, item.source
        reply, usage = asyncio.run(completion(settings, connection, messages, max_tokens=max_tokens))
        result = normalize(purpose, reply, binding)
    except Problem as error:
        failed(sessions, request_id, error, usage=usage)
    except Exception as error:
        logging.error("assistant_failed id=%s type=%s", request_id, type(error).__name__)
        failed(sessions, request_id, Problem(502, "PROVIDER_ERROR", "调用模型失败，请重新生成"))
    else:
        # 期间被取消时不覆盖取消结果。
        assistant_write(sessions, request_id, "running", status="succeeded", result=result,
                        usage=counted_usage(usage))
    return True


def counted_usage(usage):
    """只保留供应商实际报告的非负整数用量，不推算费用。"""
    if not isinstance(usage, dict):
        return {}
    return {key: value for key, value in usage.items()
            if key in {"prompt_tokens", "completion_tokens", "total_tokens"}
            and type(value) is int and value >= 0}


def failed(sessions, request_id, error, *, usage=None):
    assistant_write(sessions, request_id, "running", status="failed",
                    error={"code": error.code, "message": error.message}, usage=counted_usage(usage))


def workflow_loop(sessions, settings, stop):
    from .services.adaptive_agent import run_once as run_adaptive
    from .services.agent_workflows import run_workflow

    while not stop.is_set():
        try:
            busy = run_workflow(sessions, settings)
            if run_adaptive(sessions, settings) or busy:
                continue
        except (Problem, SQLAlchemyError) as error:
            logging.warning("workflow_cycle_failed type=%s", type(error).__name__)
        stop.wait(1)


def main():
    from .services.mock_worker import run_mock
    from .services.agent_workflows import recover_workflows

    settings = Settings()
    engine = make_engine(settings.db_url)
    sessions = make_session_factory(engine)
    stop = Event()
    try:
        with exclusive_runner(settings):
            recover_interrupted(sessions)
            recover_workflows(sessions)
            workflow = Thread(target=workflow_loop, args=(sessions, settings, stop), name="agent-workflows", daemon=True)
            workflow.start()
            try:
                while True:
                    # Workflow downloads do not hold up the existing queues.
                    try:
                        busy = run_mock(sessions, settings)
                    except (Problem, SQLAlchemyError) as error:
                        logging.warning("mock_cycle_failed type=%s", type(error).__name__)
                        busy = False
                    busy = run_one(sessions, settings) or busy
                    busy = run_assistant(sessions, settings) or busy
                    if not busy:
                        time.sleep(1)
            finally:
                stop.set()
                # Hold the exclusive runner lock until any claimed bounded download has retired.
                workflow.join()
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
