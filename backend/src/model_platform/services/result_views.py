"""评估对比与服务调用元数据；不在汇总接口返回输入正文。"""
from datetime import timedelta
import math

from sqlalchemy import case, func, select

from ..database import aware, utcnow
from ..errors import Problem
from ..job_models import Execution, Job, ServiceCall
from ..models import Dataset, DatasetVersion, ModelAsset, ModelVersion, User
from ..permissions import workspace_access
from .call_lifecycle import QUEUE_LIMIT, idle_deadline
from .common import serialize
from .jobs import get_job
from .reports import METRICS, classification_metrics


def compare_evaluations(db, actor, workspace_id, identifiers):
    workspace_access(db, actor, workspace_id, "training.read")
    if not 2 <= len(identifiers) <= 6 or len(set(identifiers)) != len(identifiers):
        raise Problem(422, "INVALID_SELECTION", "请选择2～6个不同的已完成评估")
    jobs = [get_job(db, actor, workspace_id, identifier) for identifier in identifiers]
    if any(job.kind != "evaluate" or job.status != "succeeded" for job in jobs):
        raise Problem(409, "EVALUATION_NOT_READY", "对比仅支持已完成的评估任务")
    first = jobs[0]
    task = first.snapshot.get("task_type")
    if not task or any(job.dataset_version_id != first.dataset_version_id or
        job.snapshot.get("task_type") != task or job.config != first.config or
        job.snapshot.get("dataset_sha256") != first.snapshot.get("dataset_sha256") for job in jobs):
        raise Problem(409, "INCOMPARABLE_EVALUATIONS", "请选择同一数据版本、任务类型和评估配置的结果")
    version = db.get(DatasetVersion, first.dataset_version_id)
    dataset = db.get(Dataset, version.dataset_id) if version else None
    if not dataset or dataset.workspace_id != workspace_id or version.sha256 != first.snapshot.get("dataset_sha256"):
        raise Problem(409, "INVALID_SOURCE", "评估数据来源无法核对")
    items = []
    for job in jobs:
        model_version = db.get(ModelVersion, job.model_version_id)
        model = db.get(ModelAsset, model_version.model_id) if model_version else None
        if not model or model.workspace_id != workspace_id or model.task_type != task:
            raise Problem(409, "INVALID_SOURCE", "评估模型来源无法核对")
        labels, matrix = job.result.get("labels"), job.result.get("confusion_matrix")
        if task == "llm_sft" or classification_metrics(labels, matrix) is None:
            labels, matrix = None, None
        metrics = {key: value for key in METRICS if type(value := job.result.get(key)) in (float, int) and math.isfinite(value)}
        items.append({"id": job.id, "name": job.name, "model_id": model.id, "model_name": model.name,
            "model_version_id": model_version.id, "model_version": model_version.version, "created_at": serialize(job)["created_at"], "metrics": metrics,
            "version_created_at": aware(model_version.created_at).isoformat(),
            "labels": labels, "confusion_matrix": matrix,
            "errors_available": "error_samples" in job.result and bool(job.result.get("error_sample_count") or job.result["error_samples"])})
    return {"task_type": task, "dataset": {"id": dataset.id, "name": dataset.name,
        "version_id": version.id, "number": version.number, "sha256": version.sha256},
        "config": first.config, "items": items}


def service_job(db, actor, workspace_id, job_id):
    job = get_job(db, actor, workspace_id, job_id)
    if job.kind != "service":
        raise Problem(422, "INVALID_SERVICE", "此任务不是在线服务")
    return job


def failure_reason():
    # 只允许固定分类进入共享历史和汇总。Worker 错误正文可能含有样本或路径。
    error = ServiceCall.result["error"].as_string()
    return case(
        (ServiceCall.status != "failed", None),
        (ServiceCall.result["code"].as_string() == "CALL_TIMEOUT", "timeout"),
        (error == "执行租约超时", "lease_expired"),
        (error.in_(("服务已结束", "服务执行已人工结案")), "service_ended"),
        (error == "Worker输出不符合部署标签约束，请检查运行版本", "invalid_label"),
        else_="execution",
    )


def service_monitor(db, job):
    now = utcnow()
    reason = failure_reason().label("reason")
    recent = db.execute(select(reason, func.count()).where(
        ServiceCall.job_id == job.id, ServiceCall.completed_at.between(now - timedelta(minutes=15), now),
        ServiceCall.status.in_(("succeeded", "failed"))).group_by(reason)).all()
    failures = {code: count for code, count in recent if code}
    completed = sum(count for _, count in recent)
    oldest = db.scalar(select(func.min(ServiceCall.created_at)).where(
        ServiceCall.job_id == job.id, ServiceCall.status == "pending"))
    lease = db.scalar(select(Execution.lease_until).where(Execution.job_id == job.id, Execution.finished_at.is_(None)))
    return {"window_minutes": 15, "completed": completed, "failure_counts": failures,
            "success_rate": (completed - sum(failures.values())) / completed if completed else None,
            "queue_limit": QUEUE_LIMIT, "timeout_seconds": db.info["settings"].call_timeout_seconds,
            "oldest_pending_seconds": max(0, int((now - aware(oldest)).total_seconds())) if oldest else None,
            "lease_expired": aware(lease) < now if lease else None, "as_of": now.isoformat()}


def call_history(db, actor, workspace_id, job_id, page, page_size, status):
    service_job(db, actor, workspace_id, job_id)
    query = select(ServiceCall).where(ServiceCall.job_id == job_id)
    if status:
        query = query.where(ServiceCall.status == status)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(query.with_only_columns(
        ServiceCall.id, ServiceCall.status, ServiceCall.created_at, ServiceCall.completed_at,
        ServiceCall.elapsed_ms, ServiceCall.created_by, failure_reason().label("failure_reason"))
        .order_by(ServiceCall.created_at.desc(), ServiceCall.id)
        .offset((page - 1) * page_size).limit(page_size)).all()
    users = {user.id: user.display_name for user in db.scalars(select(User).where(User.id.in_({row.created_by for row in rows})))}
    return [{"id": row.id, "status": row.status, "created_at": aware(row.created_at).isoformat(),
             "failure_reason": row.failure_reason,
             "completed_at": aware(row.completed_at).isoformat() if row.completed_at else None, "elapsed_ms": row.elapsed_ms,
             "is_mine": row.created_by == actor.id, "actor_name": users.get(row.created_by, "未知成员")} for row in rows], {
                 "page": page, "page_size": page_size, "total": total}


def call_statistics(db, actor, workspace_id, job_id):
    job = service_job(db, actor, workspace_id, job_id)
    counts = dict(db.execute(select(ServiceCall.status, func.count()).where(
        ServiceCall.job_id == job_id).group_by(ServiceCall.status)).all())
    measured, mean, low, high = db.execute(select(func.count(ServiceCall.elapsed_ms),
        func.avg(ServiceCall.elapsed_ms), func.min(ServiceCall.elapsed_ms), func.max(ServiceCall.elapsed_ms))
        .where(ServiceCall.job_id == job_id)).one()
    # 与记录分页无关，仅取已完成调用的时间、耗时和状态。
    recent = db.execute(select(ServiceCall.completed_at, ServiceCall.elapsed_ms, ServiceCall.status)
        .where(ServiceCall.job_id == job_id, ServiceCall.status.in_(("succeeded", "failed")),
               ServiceCall.completed_at.is_not(None), ServiceCall.elapsed_ms.is_not(None))
        .order_by(ServiceCall.completed_at.desc(), ServiceCall.id.desc()).limit(50)).all()
    deadline = idle_deadline(db, job, counts.get("pending", 0))
    return {"monitor": service_monitor(db, job), "total": sum(counts.values()), "pending": counts.get("pending", 0),
            "idle_stop_at": deadline.isoformat() if deadline else None,
            "succeeded": counts.get("succeeded", 0), "failed": counts.get("failed", 0),
            "measured_calls": measured, "mean_ms": round(mean) if mean is not None else None,
            "min_ms": low, "max_ms": high,
            "latency_samples": [{"completed_at": aware(at).isoformat(), "elapsed_ms": ms, "status": status}
                                for at, ms, status in reversed(recent)]}
