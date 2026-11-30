"""Stage 33-4 审计列表行 details 字段收敛（32-5 残留）：32-5 给 storage.reconcile
审计事件记的 details（失败清单）只供 latest-failures 专用接口读回，核查确认
前端没有任何地方读取审计行/动态行的 details（只读 ApiError 的 details，与审
计行无关），导出 CSV 又用固定列——所以三处列表面（管理端审计列表、工作空间
审计列表、工作空间动态）序列化时去掉 details 字段，只保留专用接口返回。

验收：三处列表行均不再含 details 键；latest-failures 仍能读回失败清单；
审计导出内容不变。"""
from sqlalchemy import select

from model_platform.models import AuditEvent
from test_stage32_5_storage_reconcile_failure_persist import (
    _fail_key, _latest_failures, _reconcile, _setup_orphans)


def _seed_reconcile_with_failure(app, admin, workspace, settings, monkeypatch):
    """走一次真实对账：3 个孤儿文件，1 个删失败——审计事件详情里留有失败清单，
    三处列表里都能看到这条 storage.reconcile 事件。"""
    keys = _setup_orphans(workspace, settings)
    _fail_key(monkeypatch, keys[1], PermissionError("拒绝访问：文件被占用"))
    data = _reconcile(admin, workspace, {"dry_run": False, "limit": 100})
    assert data["deleted_count"] == 2 and len(data["failed"]) == 1
    with app.state.sessions() as db:
        event = db.scalar(select(AuditEvent).where(
            AuditEvent.action == "storage.reconcile",
            AuditEvent.workspace_id == workspace).order_by(
            AuditEvent.created_at.desc(), AuditEvent.id.desc()))
        assert event is not None and event.details["failed"][0]["storage_key"] == keys[1]
    return keys[1]


def test_audit_list_rows_no_longer_carry_details(app, admin, workspace, settings, monkeypatch):
    """管理端审计列表与工作空间审计列表的行里不再有 details 键。"""
    _seed_reconcile_with_failure(app, admin, workspace, settings, monkeypatch)
    rows = admin.get("/api/v1/admin/asset-catalog/audit",
                     params={"space": workspace}).json()["data"]
    assert rows, "审计列表应含 storage.reconcile 事件"
    assert any(row["action"] == "storage.reconcile" for row in rows)
    assert all("details" not in row for row in rows)
    rows = admin.get(f"/api/v1/workspaces/{workspace}/audit").json()["data"]
    assert rows, "工作空间审计列表应含 storage.reconcile 事件"
    assert any(row["action"] == "storage.reconcile" for row in rows)
    assert all("details" not in row for row in rows)


def test_overview_activity_rows_no_longer_carry_details(app, admin, workspace, settings, monkeypatch):
    """工作空间动态（overview activity）的行里也不再有 details 键。"""
    _seed_reconcile_with_failure(app, admin, workspace, settings, monkeypatch)
    activity = admin.get(f"/api/v1/workspaces/{workspace}/overview").json()["data"]["activity"]
    assert activity, "动态应含 storage.reconcile 事件"
    assert any(row["action"] == "storage.reconcile" for row in activity)
    assert all("details" not in row for row in activity)


def test_latest_failures_still_returns_details(app, admin, workspace, settings, monkeypatch):
    """专用接口不受影响：latest-failures 仍能从事件详情读回失败清单。"""
    key = _seed_reconcile_with_failure(app, admin, workspace, settings, monkeypatch)
    latest = _latest_failures(admin, workspace)
    assert len(latest["failed"]) == 1
    assert latest["failed"][0]["storage_key"] == key
    assert latest["failed"][0]["error_type"] == "PermissionError"
