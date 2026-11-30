from typing import Annotated

from fastapi import APIRouter, Query, Request
from sqlalchemy import select

from ..compute_models import ComputeDevice
from ..errors import Problem, response
from ..governance_schemas import ArchiveInput, BudgetInput, DevicePolicyInput, ReconcileInput, StorageReconcileInput
from ..models import Dataset, Membership, ModelAsset, User, UserGroup
from ..permissions import require_admin, require_workspace_admin, workspace_access
from ..services.asset_lifecycle import set_archive
from ..services.budgets import (
    budget_view,
    save_budget,
    save_workspace_budget,
    storage_usage,
    workspace_budget_view,
    workspace_governance_summary,
)
from ..services.common import find_asset
from ..services.compute import get_visible_node
from ..services.execution_reviews import reconcile, review_view
from ..services.monitoring import history
from ..services.resource_policies import device_policy, save_device_policy
from ..services.storage_reconciliation import latest_reconcile_failures, reconcile_workspace_storage
from .deps import Actor, Db

router = APIRouter(prefix='/api/v1', tags=['资源治理与归档'])


@router.get('/resources/nodes/{node_id}/history')
def node_history(node_id: str, device_id: str, request: Request, actor: Actor, db: Db,
                 hours: Annotated[int, Query(ge=1, le=168)] = 24):
    node = get_visible_node(db, actor, node_id, 'resources.read')
    return response(request, history(db, node, device_id, hours))


def find_device(db, identifier):
    device = db.get(ComputeDevice, identifier)
    if not device:
        raise Problem(404, 'NOT_FOUND', '设备不存在')
    return device


@router.get('/resources/devices/{device_id}/policy')
def get_policy(device_id: str, request: Request, actor: Actor, db: Db):
    require_admin(db, actor, 'resources.manage')
    find_device(db, device_id)
    return response(request, device_policy(db, device_id))


@router.post('/resources/devices/{device_id}/policy')
def update_policy(device_id: str, payload: DevicePolicyInput, request: Request, actor: Actor, db: Db):
    require_admin(db, actor, 'resources.manage')
    device = find_device(db, device_id)
    node = get_visible_node(db, actor, device.node_id, 'resources.manage')
    return response(request, save_device_policy(db, actor, node, device, payload))


@router.get('/admin/resource-principals')
def principals(request: Request, actor: Actor, db: Db):
    require_admin(db, actor, 'resources.manage')
    return response(request, {'users': [{'id': row.id, 'name': row.display_name} for row in db.scalars(select(User).order_by(User.id))],
        'groups': [{'id': row.id, 'name': row.name} for row in db.scalars(select(UserGroup).order_by(UserGroup.id))]})


@router.get('/admin/groups/{group_id}/budget')
def get_budget(group_id: str, request: Request, actor: Actor, db: Db):
    require_admin(db, actor, 'groups.manage')
    return response(request, budget_view(db, group_id))


@router.post('/admin/groups/{group_id}/budget')
def update_budget(group_id: str, payload: BudgetInput, request: Request, actor: Actor, db: Db):
    require_admin(db, actor, 'groups.manage')
    return response(request, save_budget(db, actor, group_id, payload))


@router.get('/admin/workspaces/{workspace_id}/budget')
def get_workspace_budget(workspace_id: str, request: Request, actor: Actor, db: Db):
    require_admin(db, actor, 'resources.manage')
    return response(request, workspace_budget_view(db, workspace_id))


@router.post('/admin/workspaces/{workspace_id}/budget')
def update_workspace_budget(workspace_id: str, payload: BudgetInput, request: Request, actor: Actor, db: Db):
    require_admin(db, actor, 'resources.manage')
    return response(request, save_workspace_budget(db, actor, workspace_id, payload))


@router.get('/workspaces/{workspace_id}/resource-principals')
def workspace_principals(workspace_id: str, request: Request, actor: Actor, db: Db):
    require_workspace_admin(db, actor, workspace_id)
    rows = db.execute(
        select(User).join(Membership, Membership.user_id == User.id)
        .where(Membership.workspace_id == workspace_id, User.active.is_(True))
        .order_by(User.account)
    ).scalars().all()
    groups = [{'id': row.id, 'name': row.name} for row in db.scalars(select(UserGroup).order_by(UserGroup.id))] if actor.is_admin else []
    return response(request, {'users': [{'id': row.id, 'name': row.display_name} for row in rows], 'groups': groups})


@router.get('/workspaces/{workspace_id}/devices/{device_id}/policy')
def get_workspace_device_policy(workspace_id: str, device_id: str, request: Request, actor: Actor, db: Db):
    require_workspace_admin(db, actor, workspace_id)
    device = find_device(db, device_id)
    from ..compute_models import ComputeNode
    node = db.get(ComputeNode, device.node_id)
    if not node or node.workspace_id != workspace_id:
        raise Problem(404, 'NOT_FOUND', '设备不属于当前工作空间')
    return response(request, device_policy(db, device_id))


@router.post('/workspaces/{workspace_id}/devices/{device_id}/policy')
def update_workspace_device_policy(workspace_id: str, device_id: str, payload: DevicePolicyInput, request: Request, actor: Actor, db: Db):
    require_workspace_admin(db, actor, workspace_id)
    device = find_device(db, device_id)
    from ..compute_models import ComputeNode
    node = db.get(ComputeNode, device.node_id)
    if not node or node.workspace_id != workspace_id:
        raise Problem(404, 'NOT_FOUND', '设备不属于当前工作空间')
    if not actor.is_admin:
        # 空间管理员仅能选择本空间成员作为设备白/黑名单，且保留平台管理员配置的用户组规则
        member_ids = set(db.scalars(select(Membership.user_id).where(Membership.workspace_id == workspace_id)).all())
        if (set(payload.allow_users) | set(payload.deny_users)) - member_ids:
            raise Problem(422, 'INVALID_PRINCIPAL', '空间管理员仅可授权本空间成员')
        current = device_policy(db, device_id)
        payload = payload.model_copy(update={'allow_groups': current['allow_groups'], 'deny_groups': current['deny_groups']})
    return response(request, save_device_policy(db, actor, node, device, payload))


@router.get('/workspaces/{workspace_id}/governance/summary')
def get_workspace_governance_summary(workspace_id: str, request: Request, actor: Actor, db: Db):
    require_workspace_admin(db, actor, workspace_id)
    return response(request, workspace_governance_summary(db, workspace_id))


@router.get('/workspaces/{workspace_id}/storage-usage')
def get_storage(workspace_id: str, request: Request, actor: Actor, db: Db):
    workspace_access(db, actor, workspace_id, 'datasets.read')
    return response(request, storage_usage(db, actor, workspace_id))


@router.post('/workspaces/{workspace_id}/datasets/{asset_id}/archive')
def archive_dataset(workspace_id: str, asset_id: str, payload: ArchiveInput, request: Request, actor: Actor, db: Db):
    workspace_access(db, actor, workspace_id, 'datasets.write')
    asset = find_asset(db, Dataset, workspace_id, asset_id)
    return response(request, set_archive(db, actor, asset, payload, 'datasets'))


@router.post('/workspaces/{workspace_id}/models/{asset_id}/archive')
def archive_model(workspace_id: str, asset_id: str, payload: ArchiveInput, request: Request, actor: Actor, db: Db):
    workspace_access(db, actor, workspace_id, 'models.write')
    asset = find_asset(db, ModelAsset, workspace_id, asset_id)
    return response(request, set_archive(db, actor, asset, payload, 'models'))


@router.get('/admin/executions/{execution_id}/review')
def execution_review(execution_id: str, request: Request, actor: Actor, db: Db):
    require_admin(db, actor, 'resources.manage')
    return response(request, review_view(db, execution_id, request.app.state.settings))


@router.post('/admin/executions/{execution_id}/reconcile')
def execution_reconcile(execution_id: str, payload: ReconcileInput, request: Request, actor: Actor, db: Db):
    require_admin(db, actor, 'resources.manage')
    return response(request, reconcile(db, actor, execution_id, payload, request.app.state.settings))


@router.post('/admin/workspaces/{workspace_id}/storage/reconcile')
def storage_reconcile(workspace_id: str, payload: StorageReconcileInput, request: Request, actor: Actor, db: Db):
    # 阶段 24-1：空间存储对账清理。默认 dry_run=true 只预览；显式
    # dry_run=false 时删除孤儿文件并记审计；缺失记账只报告不删行。
    # 阶段 28-4：预览按 limit/offset 分页（默认每页 100），清理按批次
    # 只删前 limit 个孤儿并返回剩余数。
    # 阶段 31-3：清理可传 skip_keys 跳过上次失败的文件（默认由前端勾选），
    # 失败清单附异常类型与原因摘要。
    require_admin(db, actor, 'resources.manage')
    return response(request, reconcile_workspace_storage(
        db, request.app.state.settings, actor, workspace_id, dry_run=payload.dry_run,
        limit=payload.limit, offset=payload.offset, skip_keys=payload.skip_keys))


@router.get('/admin/workspaces/{workspace_id}/storage/reconcile/latest-failures')
def storage_reconcile_latest_failures(workspace_id: str, request: Request, actor: Actor, db: Db):
    # 阶段 32-5：读回最近一次清理的失败清单（31-3 残留）。失败清单持久化
    # 在 storage.reconcile 审计事件详情里，对账页进页即读回展示，刷新后
    # 仍可见；无记录或最近一次清理无失败时返回空清单。
    # 阶段 33-2：读回时按磁盘现状核对，已不在磁盘的失败文件不再返回。
    require_admin(db, actor, 'resources.manage')
    return response(request, latest_reconcile_failures(db, request.app.state.settings, workspace_id))
