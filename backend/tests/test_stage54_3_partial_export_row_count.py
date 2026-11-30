"""Stage 54-3 partial 导出事件行数在审计列表展示（53-3 残留）：管理端审计列表
的“结果”列对 partial 的 audit.export 事件追加“（已导出 N 行）”，只读
details.exported_rows；details 本身仍不进列表行（33-4 口径），非 partial
事件与缺字段行不改动。"""
from datetime import datetime, timezone

from sqlalchemy import select

from model_platform.database import new_id
from model_platform.models import AuditEvent, User


def seed_export_events(app, workspace):
    """造四条 audit.export 事件：带行数的 partial、缺 details 的 partial、
    有 details 但缺行数的 partial、带行数的 success。"""
    with app.state.sessions() as db:
        owner = db.scalar(select(User).where(User.account == 'owner'))
        events = [
            AuditEvent(id=new_id('evt'), actor_id=owner.id, workspace_id=workspace,
                       action='audit.export', target_id='exp-partial',
                       result='partial', details={'exported_rows': 2},
                       created_at=datetime(2026, 11, 20, 16, tzinfo=timezone.utc)),
            AuditEvent(id=new_id('evt'), actor_id=owner.id, workspace_id=workspace,
                       action='audit.export', target_id='exp-partial-nodetails',
                       result='partial', details=None,
                       created_at=datetime(2026, 11, 21, 16, tzinfo=timezone.utc)),
            AuditEvent(id=new_id('evt'), actor_id=owner.id, workspace_id=workspace,
                       action='audit.export', target_id='exp-partial-no-rows',
                       result='partial', details={'error_type': 'RuntimeError'},
                       created_at=datetime(2026, 11, 22, 16, tzinfo=timezone.utc)),
            AuditEvent(id=new_id('evt'), actor_id=owner.id, workspace_id=workspace,
                       action='audit.export', target_id='exp-success',
                       result='success', details={'exported_rows': 5},
                       created_at=datetime(2026, 11, 23, 16, tzinfo=timezone.utc)),
        ]
        db.add_all(events)
        db.commit()


def _export_rows(admin, workspace):
    result = admin.get("/api/v1/admin/asset-catalog/audit",
                       params={"space": workspace, "page_size": 50, "page": 1})
    assert result.status_code == 200, result.text
    rows = [row for row in result.json()["data"] if row["action"] == "audit.export"]
    return {row["target_id"]: row for row in rows}


def test_audit_list_partial_export_row_has_exported_rows(app, admin, workspace):
    """partial 行带行数：details.exported_rows 为 2 的 partial 事件行上
    exported_rows == 2，且 details 本身不进列表行。"""
    seed_export_events(app, workspace)
    rows = _export_rows(admin, workspace)
    row = rows["exp-partial"]
    assert row["result"] == "partial"
    assert row["exported_rows"] == 2
    assert "details" not in row


def test_audit_list_non_partial_and_missing_rows_unchanged(app, admin, workspace):
    """非 partial 行与缺字段行不变：缺 details、details 里缺行数、success
    带行数三类行上均无 exported_rows 键。"""
    seed_export_events(app, workspace)
    rows = _export_rows(admin, workspace)
    for target in ("exp-partial-nodetails", "exp-partial-no-rows", "exp-success"):
        assert "exported_rows" not in rows[target], target
        assert "details" not in rows[target], target
