from datetime import timedelta
import hashlib
import json
import uuid

from sqlalchemy import select, update

from ..compute_models import ComputeDevice
from ..database import new_id, utcnow
from ..errors import Problem
from ..job_models import Execution, ExecutionEvent, Job, ServiceCall
from ..models import DatasetVersion, ModelVersion, User
from .artifact_files import validate_artifact
from .common import audit, commit
from .file_storage import delete_object, resolve_key, write_atomic
from .jobs import source_job
from .call_lifecycle import finish_call


def owned_execution(db, node, execution_id, *, lock=False):
    if lock:
        db.execute(update(Execution).where(Execution.id == execution_id, Execution.node_id == node.id).values(event_seq=Execution.event_seq).execution_options(synchronize_session=False))
    execution = db.scalar(select(Execution).where(Execution.id == execution_id, Execution.node_id == node.id).execution_options(populate_existing=True))
    if not execution:
        raise Problem(404, "NOT_FOUND", "执行不存在")
    return execution, db.get(Job, execution.job_id)


def add_event(db, node, execution_id, payload):
    return add_events(db, node, execution_id, [payload])


def add_events(db, node, execution_id, rows):
    execution, job = owned_execution(db, node, execution_id, lock=True)
    existing = {event.seq: event for event in db.scalars(select(ExecutionEvent).where(
        ExecutionEvent.execution_id == execution.id, ExecutionEvent.seq.in_([row.seq for row in rows]),
    ))}
    cursor, status = execution.event_seq, job.status
    additions = []
    latest_distribution = None
    # Validate the complete batch before altering state: conflicts cannot
    # partially advance the durable stream or the training state.
    for payload in rows:
        previous = existing.get(payload.seq)
        if previous:
            if previous.type != payload.type or previous.payload != payload.payload:
                raise Problem(409, "EVENT_CONFLICT", "相同序号的事件内容不同")
            continue
        if execution.finished_at or payload.seq != cursor + 1:
            raise Problem(409, "EVENT_SEQUENCE", "事件序号不连续")
        if status not in {"preparing", "running", "ready", "stopping"}:
            raise Problem(409, "INVALID_STATE", "任务当前状态不允许上报事件")
        if payload.type == "metric":
            values = payload.payload
            if not values or any(type(value) not in (float, int) for value in values.values()):
                raise Problem(422, "INVALID_METRIC", "指标必须是数值")
        if payload.type == "distribution":
            if job.kind != "train" or job.mock:
                raise Problem(422, "INVALID_DISTRIBUTION", "仅真实训练可以报告参数分布")
            if latest_distribution is None:
                previous = db.scalar(select(ExecutionEvent.payload).where(
                    ExecutionEvent.execution_id == execution.id, ExecutionEvent.type == "distribution",
                ).order_by(ExecutionEvent.seq.desc()).limit(1))
                latest_distribution = (previous["epoch"], previous["step"]) if previous else (0, 0)
            epoch, step = payload.payload["epoch"], payload.payload["step"]
            if epoch <= latest_distribution[0] or step <= latest_distribution[1]:
                raise Problem(409, "DISTRIBUTION_SEQUENCE", "参数分布每轮最多一次，轮次和优化步须递增")
            latest_distribution = epoch, step
        if payload.type == "ready" and job.kind != "service":
            raise Problem(409, "INVALID_STATE", "该任务不是在线服务")
        if payload.type == "started" and status == "preparing":
            status = "running"
        elif payload.type == "ready" and status in {"preparing", "running"}:
            status = "ready"
        additions.append(ExecutionEvent(id=f"{execution.id}:{payload.seq}", execution_id=execution.id,
                                        seq=payload.seq, type=payload.type, payload=payload.payload))
        cursor = payload.seq
    if additions:
        if job.status != status:
            job.status = status
            job.revision += 1
        db.add_all(additions)
        execution.event_seq = cursor
        execution.status = status
        execution.lease_until = utcnow() + timedelta(seconds=30)
        commit(db)
    return {"next_seq": cursor + 1}


def control(db, node, execution_id):
    execution, job = owned_execution(db, node, execution_id, lock=True)
    execution.lease_until = utcnow() + timedelta(seconds=30)
    pending = []
    if job.kind == "service" and job.status == "ready":
        pending = [{"id": call.id, "input": call.input} for call in db.scalars(select(ServiceCall).where(ServiceCall.job_id == job.id, ServiceCall.status == "pending").order_by(ServiceCall.created_at).limit(16))]
    commit(db)
    return {"stop": job.status == "stopping", "finished": execution.finished_at is not None, "calls": pending,
            "telemetry_batch": 1}


def input_path(db, settings, node, execution_id, model=False):
    execution, job = owned_execution(db, node, execution_id)
    if job.mock:
        raise Problem(409, "MOCK_NO_INPUT_FILES", "模拟执行不下载数据或模型文件")
    if execution.finished_at:
        raise Problem(409, "EXECUTION_FINISHED", "执行已结束")
    if model:
        version = db.get(ModelVersion, job.model_version_id)
        if version and version.source_ref.startswith("upload://") and version.storage_key and version.sha256:
            key, sha = version.storage_key, version.sha256
        else:
            parent = source_job(db, job.workspace_id, version)
            if not parent:
                raise Problem(404, "NOT_FOUND", "该模型无需下载平台产物")
            key, sha = parent.artifact_key, parent.artifact_sha256
    else:
        data = db.get(DatasetVersion, job.dataset_version_id)
        if not data:
            raise Problem(404, "NOT_FOUND", "该执行没有数据输入")
        key, sha = data.storage_key, data.sha256
    path = resolve_key(settings, key)
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != sha:
        raise Problem(409, "FILE_NOT_READY", "输入文件缺失或校验失败")
    return path, sha


def store_artifact(db, settings, node, execution_id, content):
    execution, job = owned_execution(db, node, execution_id, lock=True)
    if job.mock or job.kind != "train" or execution.finished_at or job.status not in {"preparing", "running"}:
        raise Problem(409, "INVALID_STATE", "当前执行不能上传产物")
    sha = validate_artifact(content, job.snapshot["trainer_id"])
    if job.artifact_sha256:
        if job.artifact_sha256 != sha:
            raise Problem(409, "ARTIFACT_CONFLICT", "该执行已上传不同的产物")
        return {"sha256": sha}
    key = f"{job.workspace_id}/artifacts/{execution.id}.zip"
    # 抢占式声明产物槽位：只有 artifact_sha256 仍为空时才能拿到。
    # owned_execution 的行锁在 PostgreSQL 上已串行化同一执行的上传，
    # 这里的条件更新再补一层数据库级保证：SQLite 下无行锁时，
    # 并发双传也只有一个能拿到槽位，另一个回滚后重读并按幂等/冲突处理，
    # 不会覆盖已落盘的产物。
    claimed = db.execute(
        update(Job).where(Job.id == job.id, Job.artifact_sha256.is_(None))
        .values(artifact_key=key, artifact_sha256=sha, artifact_bytes=len(content),
                revision=Job.revision + 1)
        .execution_options(synchronize_session=False))
    if claimed.rowcount != 1:
        db.rollback()
        current = db.scalar(select(Job.artifact_sha256).where(Job.id == job.id))
        if current == sha:
            return {"sha256": sha}
        raise Problem(409, "ARTIFACT_CONFLICT", "该执行已上传不同的产物")
    from .budgets import charge_objects
    actor = db.get(User, job.created_by)
    charge_objects(db, actor, [{'id': 'artifact:' + job.id, 'workspace_id': job.workspace_id,
        'kind': 'artifact', 'object_id': job.id, 'storage_key': key, 'size_bytes': len(content)}])
    try:
        # 每次上传用唯一临时文件名，写盘与提交之间不与并发上传共用暂存文件。
        write_atomic(settings, key, content, staged_name=f"{execution.id}.{uuid.uuid4().hex}.zip")
        commit(db)
    except Exception:
        db.rollback()
        delete_object(settings, key)
        raise
    return {"sha256": sha}


def _training_outcome(db, execution, status, result, mock=False):
    """仅在结案事务中写一次，涵盖子进程尚未启动和产物传输失败的情况。"""
    level, message = "INFO", "模型产物已接收，训练完成"
    if status == "stopped":
        level, message = "WARN", "训练已停止"
    elif status == "failed":
        stage = {"preparing": "运行环境准备", "input_transfer": "输入传输", "model_loading": "模型加载",
                 "training": "训练", "artifact_upload": "模型产物上传"}.get(str(result.get("failure_stage")), "任务执行")
        reason = {"OUT_OF_MEMORY": "内存不足", "NON_FINITE_LOSS": "损失出现非有限值",
                  "FILE_NOT_READY": "输入文件未就绪", "MODEL_NOT_READY": "模型未就绪",
                  "EMPTY_DATASET": "数据集为空", "RUNTIME_ERROR": "运行时异常"}.get(str(result.get("failure_code")))
        level, message = "ERROR", f"{stage}失败" + (f"：{reason}" if reason else "")
    # 不把原始异常、路径或第三方库堆栈复制到可下载的日志。
    if mock and status == "succeeded":
        message = "模拟调度完成，未启动真实训练或生成模型权重"
    execution.event_seq += 1
    db.add(ExecutionEvent(id=f"{execution.id}:{execution.event_seq}", execution_id=execution.id,
        seq=execution.event_seq, type="log", payload={"message": message, "level": level}))


def finish(db, node, execution_id, payload, settings=None):
    execution, job = owned_execution(db, node, execution_id, lock=True)
    fingerprint = hashlib.sha256(json.dumps(payload.model_dump(mode="json"), sort_keys=True).encode()).hexdigest()
    if execution.finished_at:
        if execution.finish_digest != fingerprint:
            raise Problem(409, "FINISH_CONFLICT", "完成结果与已确认记录不同")
        return {"accepted": True, "status": job.status}
    if job.status not in {"preparing", "running", "ready", "stopping"}:
        raise Problem(409, "INVALID_STATE", "任务当前状态不允许结案")
    if "error_samples" in payload.result:
        from .evaluation_errors import validate_errors
        validate_errors(db, settings, job, payload.result)
    status = "stopped" if job.status == "stopping" else payload.status
    if status == "succeeded" and job.kind == "train" and not job.mock and not job.artifact_sha256:
        raise Problem(409, "ARTIFACT_REQUIRED", "成功训练需要先回传模型产物")
    if status == "succeeded" and job.kind == "service":
        status = "stopped"
    preempted = bool(job.preempted_by and status == "stopped")
    error = "被高优先级任务抢占，已停止并重新排队" if preempted else payload.error
    # 原子校验源状态白名单，防止与取消/停止并发竞争或复活终态任务。
    res = db.execute(
        update(Job)
        .where(Job.id == job.id, Job.status.in_(("preparing", "running", "ready", "stopping")))
        .values(status=status, result=payload.result, error=error, revision=Job.revision + 1)
        .execution_options(synchronize_session=False)
    )
    if res.rowcount != 1:
        db.rollback()
        raise Problem(409, "INVALID_STATE", "任务当前状态不允许结案")
    db.refresh(job)
    if status == "succeeded" and job.kind == "train" and not job.mock:
        version = db.get(ModelVersion, job.model_version_id)
        output = ModelVersion(id=new_id("mvr"), model_id=version.model_id, version=f"run-{job.id[-12:]}",
                              source_ref=f"artifact://{job.id}", status="available", created_by=job.created_by)
        db.add(output); db.flush(); job.output_model_version_id = output.id
    if preempted:
        requeued = Job(
            id=new_id("job"), workspace_id=job.workspace_id, created_by=job.created_by, project_id=job.project_id,
            name=(job.name[:84] + " · 抢占重排")[:100], kind=job.kind, status="queued",
            model_version_id=job.model_version_id, dataset_version_id=job.dataset_version_id,
            device_kind=job.device_kind, min_memory_mb=job.min_memory_mb, node_id=job.node_id, device_id=job.device_id,
            priority=job.priority, gpu_count=job.gpu_count, mock=job.mock,
            config=dict(job.config or {}), snapshot=dict(job.snapshot or {}),
        )
        db.add(requeued); db.flush()
        job.result = {**(job.result or {}), "preempted_by": job.preempted_by, "requeued_job_id": requeued.id}
        actor = db.get(User, job.created_by)
        audit(db, actor, "jobs.preempt.requeue", requeued.id, job.workspace_id)
    execution.status, execution.finished_at, execution.finish_digest = status, utcnow(), fingerprint
    if job.kind == "train":
        _training_outcome(db, execution, status, payload.result, mock=job.mock)
    db.execute(update(ComputeDevice).where(
        ComputeDevice.reserved_execution_id.startswith(execution.id, autoescape=True)).values(reserved_execution_id=None))
    if job.kind == "service":
        for call in db.scalars(select(ServiceCall).where(ServiceCall.job_id == job.id, ServiceCall.status == "pending")):
            finish_call(call, "failed", {"error": "服务已结束"})
    commit(db)
    return {"accepted": True, "status": job.status}
