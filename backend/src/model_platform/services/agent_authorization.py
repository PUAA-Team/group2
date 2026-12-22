"""助手授权只约束代操作；正常业务 API 不通过此表获得额外权限。"""
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from ..assistant_models import AgentAuthorization as Grant
from ..database import aware, new_id, utcnow
from ..errors import Problem
from ..job_schemas import JobInput
from ..permissions import require_training_type, workspace_access
from .agent_registry import (WORKFLOW_OPS, check_access, enabled_operations, entry, run_query,
                             workflow_access, workflow_grant_entries)
from .common import audit, commit
from .jobs import get_job, inputs, submit_job

SCOPES = ("workspace_id", "actor_id", "operation", "target")


def _scope(db, workspace_id, actor, operation, target):
    return db.scalar(select(Grant).where(Grant.workspace_id == workspace_id, Grant.actor_id == actor.id,
        Grant.operation == operation, Grant.target == target))


def _lock(db, row):
    # PostgreSQL 和 SQLite 都以写事务串行授权消费与撤销。
    db.execute(update(Grant).where(Grant.id == row.id).values(nonce=Grant.nonce)
               .execution_options(synchronize_session=False))
    db.refresh(row)


def _live(row):
    return row.state in {"active", "pending"} and (row.expires_at is None or aware(row.expires_at) > utcnow())


def _upsert(db, actor, space, operation, target, mode, state, limit, *, target_revision=None):
    insert = pg_insert if db.bind.dialect.name == "postgresql" else sqlite_insert
    values = {"mode": mode, "state": state, "nonce": new_id("aci"), "limit": limit,
              "target_revision": target_revision, "expires_at": None if mode == "always" else utcnow() + timedelta(minutes=10)}
    statement = insert(Grant).values(id=new_id("agc"), workspace_id=space, actor_id=actor.id,
                                      operation=operation, target=target, **values)
    return db.scalars(statement.on_conflict_do_update(index_elements=list(SCOPES), set_=values)
        .returning(Grant).execution_options(populate_existing=True)).one()


def _view(row):
    return {"id": row.id, "tool": row.operation, "target": row.target, "mode": row.mode, "state": row.state,
            "limit": row.limit, "expires_at": aware(row.expires_at).isoformat() if row.expires_at else None}


def list_grants(db, actor, space):
    workspace_access(db, actor, space, "assistants.use")
    rows = db.scalars(select(Grant).where(Grant.workspace_id == space, Grant.actor_id == actor.id,
        Grant.state.in_(("active", "pending"))).order_by(Grant.operation, Grant.id).limit(200))
    return {"operations": enabled_operations(db, actor, space) + workflow_grant_entries(db, actor, space),
            "grants": [_view(row) for row in rows if _live(row)]}


def grant_tool(db, actor, space, payload):
    target = payload.job_id or ""
    if payload.tool in WORKFLOW_OPS:
        row = save_workflow_grant(db, actor, space, payload.tool, payload.mode)
    else:
        check_access(db, actor, space, payload.tool, target)
        row = _upsert(db, actor, space, payload.tool, target, payload.mode, "active", payload.limit)
    audit(db, actor, "agent.authorize." + payload.tool, row.id, space)
    value = _view(row)
    commit(db)
    return value


def _owned(db, actor, space, grant_id):
    workspace_access(db, actor, space, "assistants.use")
    row = db.get(Grant, grant_id)
    if row is None or (row.workspace_id, row.actor_id) != (space, actor.id):
        raise Problem(404, "NOT_FOUND", "授权记录不存在")
    _lock(db, row)
    return row


def revoke_grant(db, actor, space, grant_id):
    row = _owned(db, actor, space, grant_id)
    if row.state != "revoked":
        row.state = "revoked"
        audit(db, actor, "agent.revoke." + row.operation, row.id, space)
    commit(db)
    return {"id": grant_id, "state": "revoked"}


def query(db, settings, actor, workspace, payload, *, persist=True):
    target = payload.job_id or ""
    space, operation = check_access(db, actor, workspace, payload.tool, target)
    row = _scope(db, workspace, actor, payload.tool, target)
    if row and _live(row):
        _lock(db, row)
        # 一次授权的参数必须完全一致；永久授权限定最大读取量。
        if row.state == "active" and _live(row) and (payload.limit == row.limit or
                row.mode == "always" and payload.limit <= row.limit):
            if row.mode == "once":
                row.state = "used"
            return run_query(db, settings, actor, workspace, payload, space, operation, persist=persist)
    return {"consent_required": True, "operation": entry(payload.tool),
            "query": payload.model_dump(exclude_none=True)}


def _draft(db, actor, space, job_id):
    workspace_access(db, actor, space, "assistants.use")
    job = get_job(db, actor, space, job_id, write=True)
    if job.created_by != actor.id:
        raise Problem(404, "NOT_FOUND", "只能提交你在本空间创建的草稿")
    workspace_access(db, actor, space, "models.read")
    if job.kind != "service":
        workspace_access(db, actor, space, "datasets.read")
    return job


def prepare_submission(db, actor, space, job_id):
    job = _draft(db, actor, space, job_id)
    if job.status != "draft":
        raise Problem(409, "INVALID_STATE", "只有草稿可以预览提交")
    payload = JobInput(**{key: getattr(job, key) for key in JobInput.model_fields})
    model, version, dataset_version, dataset = inputs(db, space, payload)
    if job.kind == "train":
        require_training_type(db, actor, model.task_type)
    row = _upsert(db, actor, space, "submit", job.id, "once", "pending", 0, target_revision=job.revision)
    audit(db, actor, "agent.submit.preview", job.id, space)
    value = {**_view(row), "nonce": row.nonce, "name": job.name, "kind": job.kind, "revision": job.revision,
             "model": model.name + " / " + version.version,
             "dataset": f"{dataset.name} / v{dataset_version.number}" if dataset else None,
             "device_kind": job.device_kind, "device_id": job.device_id, "mock": job.mock,
             "gpu_count": job.gpu_count, "config": {key: job.config.get(key) for key in
                                                    ("epochs", "batch_size", "learning_rate")}}
    commit(db)
    return value


def approve_submission(db, settings, actor, space, approval):
    row = _owned(db, actor, space, approval.grant_id)
    if row.operation != "submit" or row.nonce != approval.nonce:
        raise Problem(409, "CONSENT_CHANGED", "请重新打开提交预览")
    job = _draft(db, actor, space, row.target)
    if row.state == "used":
        return {"id": job.id, "kind": job.kind, "status": job.status, "already_submitted": True}
    if row.state != "pending" or not _live(row):
        raise Problem(409, "CONSENT_EXPIRED", "授权已撤销或过期，请重新预览")
    if job.revision != row.target_revision or job.status != "draft":
        raise Problem(409, "DRAFT_CHANGED", "草稿已变化，请重新预览")
    row.state = "used"
    audit(db, actor, "agent.submit.confirm", job.id, space)
    # 公共提交函数在成功时统一提交状态、授权消费、审计和排队记录。
    submitted = submit_job(db, settings, actor, job, row.target_revision)
    return {"id": submitted.id, "kind": submitted.kind, "status": submitted.status, "already_submitted": False}


def save_workflow_grant(db, actor, workspace_id, tool, mode):
    workflow_access(db, actor, workspace_id, tool)
    return _upsert(db, actor, workspace_id, tool, "", mode, "active", 1)


def consume_workflow_grant(db, actor, workspace_id, tool):
    workflow_access(db, actor, workspace_id, tool)
    row = _scope(db, workspace_id, actor, tool, "")
    if row is None or not _live(row):
        return False
    _lock(db, row)
    if row.state != "active" or not _live(row):
        return False
    if row.mode == "once":
        row.state = "used"
    return True
