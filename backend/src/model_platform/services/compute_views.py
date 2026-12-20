from datetime import timedelta

from sqlalchemy import and_, case, func, or_, select

from ..compute_models import MANAGED_MOCK_PREFIX, ComputeDevice, ComputeNode
from ..database import aware, utcnow
from ..governance_models import DevicePolicy
from .common import serialize
from .resource_policies import node_is_online, policy_allows


def node_view(db, node, settings, *, actor=None):
    value = serialize(node, exclude=("credential_digest", "machine_id", "heartbeat_digest", "credential_expires_at"))
    online = node_is_online(node, settings)
    status = "已撤销" if node.revoked else "待审核" if not node.approved else "离线" if not online else "暂停接收" if not node.enabled else "在线"
    devices = db.execute(select(ComputeDevice, DevicePolicy.value)
        .outerjoin(DevicePolicy, DevicePolicy.id == ComputeDevice.id)
        .where(ComputeDevice.node_id == node.id).order_by(ComputeDevice.kind, ComputeDevice.id))
    value.update(status=status, online=online,
                 managed_mock=node.installation_id.startswith(MANAGED_MOCK_PREFIX),
                 devices=[device_view(device, node, online, rule or {}, actor) for device, rule in devices])
    return value


def device_view(device, node, online, rule, actor):
    value = serialize(device)
    if device.reserved_execution_id:
        status = "失联占用" if not online else "使用中"
    elif not online or not node.approved or node.revoked or not device.present:
        status = "不可用"
    elif not node.enabled or not rule.get("enabled", True):
        status = "暂停接收"
    else:
        status = "空闲"
    value["status"] = status
    value["purpose"] = rule.get("purpose", "shared")
    if actor is not None:
        value["selectable"] = bool(online and node.approved and not node.revoked and node.enabled
                                   and device.present and policy_allows(rule, actor))
    return value


def resource_summary(db, settings, workspace_id=None):
    cutoff = utcnow() - timedelta(seconds=settings.node_timeout_seconds)
    fresh = ComputeNode.last_seen_at >= cutoff
    approved = and_(ComputeNode.approved.is_(True), ComputeNode.revoked.is_(False))
    online = and_(fresh, approved, ComputeNode.enabled.is_(True))
    real_node = func.coalesce(ComputeNode.inventory["is_mock"].as_boolean(), False).is_(False)
    scope = [] if workspace_id is None else [ComputeNode.workspace_id == workspace_id]
    total, ready = db.execute(select(func.count(), func.count(case((online, 1))))
                              .select_from(ComputeNode).where(*scope, approved, real_node)).one()
    occupied = ComputeDevice.reserved_execution_id.is_not(None)
    rows = db.execute(select(ComputeNode.id, ComputeNode.inventory, ComputeNode.last_seen_at,
                             ComputeDevice.kind, ComputeDevice.hardware_id, ComputeDevice.reserved_execution_id)
        .select_from(ComputeDevice).join(ComputeNode, ComputeNode.id == ComputeDevice.node_id)
        .where(*scope, approved, real_node, or_(ComputeDevice.present.is_(True), occupied))).all()
    # 有宿主标识的 Worker 按宿主归并物理设备；无法辨认宿主的旧 Worker 每个节点独立成组，避免误合并。
    physical = {}
    for node_id, inventory, last_seen_at, kind, hardware_id, reserved in rows:
        host_id = (inventory or {}).get("host_id")
        host = f"host:{host_id}" if host_id else f"node:{node_id}"
        key = (host, "cpu") if kind == "cpu" else (host, kind, hardware_id)
        item = physical.setdefault(key, {"kind": kind, "occupied": False, "disconnected": False})
        if reserved:
            item["occupied"] = True
            if not last_seen_at or aware(last_seen_at) < cutoff:
                item["disconnected"] = True
    counts = {kind: {"total": 0, "occupied": 0, "disconnected_occupied": 0} for kind in ("cpu", "cuda")}
    for item in physical.values():
        bucket = counts[item["kind"]]
        bucket["total"] += 1
        bucket["occupied"] += int(item["occupied"])
        bucket["disconnected_occupied"] += int(item["disconnected"])
    return {"nodes": {"total": total, "online": ready}, **counts}
