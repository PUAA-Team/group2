"""每个账号在一个空间内保留一条训练助手连接，历史请求继续引用原记录。"""
from sqlalchemy import select, update

from ..administration_models import ModelConnection
from ..database import new_id
from ..errors import Problem
from .assistant_policy import policy_view
from .common import audit, commit
from .model_connections import secret_path, store_secret


def own_connection(db, actor, workspace_id):
    return db.scalar(select(ModelConnection).where(
        ModelConnection.personal_workspace_id == workspace_id, ModelConnection.created_by == actor.id))


def personal_view(item):
    if not item:
        return {"revision": 0}
    if not item.active:
        return {"revision": item.revision}
    return {"id": item.id, "revision": item.revision, "model": item.model, "endpoint": item.endpoint}


def change_personal(db, settings, actor, workspace_id, revision, payload=None):
    if payload:
        policy = policy_view(db, workspace_id)
        if not (policy["enabled"] and policy["allow_personal_agent"] and "agent" in policy["scopes"]):
            raise Problem(403, "OUTBOUND_NOT_AUTHORIZED", "空间尚未允许个人模型")
    item = own_connection(db, actor, workspace_id)
    if (item.revision if item else 0) != revision:
        raise Problem(412, "REVISION_MISMATCH", "个人模型已更新，请重新读取")
    if not payload and (not item or not item.active):
        raise Problem(404, "NOT_FOUND", "尚未配置个人模型")
    old_ref = item.secret_ref if item else None
    # 变更地址时也必须重新输入密钥，避免把之前的凭据转发给另一个服务。
    new_ref = store_secret(settings, payload.secret) if payload else None
    values = dict(endpoint=payload.endpoint if payload else "", model=payload.model if payload else "",
                  secret_ref=new_ref, active=bool(payload))
    try:
        if item:
            changed = db.execute(update(ModelConnection).where(ModelConnection.id == item.id,
                ModelConnection.revision == revision).values(**values, revision=revision + 1))
            if changed.rowcount != 1:
                raise Problem(412, "REVISION_MISMATCH", "个人模型已更新，请重新读取")
        else:
            item = ModelConnection(id=new_id("con"), name="个人模型", capabilities=["text"], health={},
                                   personal_workspace_id=workspace_id, created_by=actor.id, **values)
            db.add(item)
        audit(db, actor, "agent.connection.save" if payload else "agent.connection.remove", item.id, workspace_id)
        commit(db)
    except Problem:
        db.rollback()
        if new_ref:
            secret_path(settings, new_ref).unlink(missing_ok=True)
        raise
    if old_ref:
        secret_path(settings, old_ref).unlink(missing_ok=True)
    db.refresh(item)
    return personal_view(item)
