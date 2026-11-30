# Stage 36-2 审计导出快照同时间戳小 id 边界钉测试（35-2 残留）：
# 35-2 的上界过滤已是 (created_at, id) 字典序比较，AuditEvent.id 是随机
# String(40) 主键、表上无单调序列列，因此同时间戳且 id 小于上界 id 的
# 中途写入事件无法与起步前已有的同组事件区分，必然进入本次文件；显式
# 回填旧时间戳的中途写入同样不超出上界，也进入本次文件。35-2 的测试只
# 钉住了 id 大于上界 id 被排除的一侧，本轮把另一侧的已核实语义钉成测试，
# 不改生产代码（核查结论），只同步更新相关 docstring 明确快照的精确边界。
from datetime import datetime, timezone

from sqlalchemy import select

from model_platform.models import AuditEvent, User
from model_platform.services import reports
from test_stage29_5_audit_export_cursor import parse_export
from test_stage35_2_audit_export_snapshot import FILTERS, SAME_TIME, _insert, seed_fixed_ids


def test_audit_export_snapshot_same_timestamp_smaller_id_insert_included(app, admin, workspace, monkeypatch):
    """同时间戳且 id 小于上界 id 的中途写入进入本次文件（已核实的边界语义）：
    种子时间全相同，上界 id 是该时间戳组里最大的既有 id；中途写入同时间戳、
    id 小于上界 id 的事件，(created_at, id) 不超出上界，游标也会按序取到它，
    因此进入本次文件。生产上 created_at 由服务端写入时取当前时间、精确到
    微秒，精确碰撞且 id 又恰好更小的概率极低，本轮只钉住语义、不改实现。"""
    seed_fixed_ids(app, workspace, 5)
    monkeypatch.setattr(reports, 'AUDIT_EXPORT_PAGE_SIZE', 2)
    with app.state.sessions() as db:
        expected_before = len(db.scalars(select(AuditEvent).where(AuditEvent.workspace_id == workspace)).all())
        owner = db.scalar(select(User).where(User.account == 'owner'))
        stream = reports.audit_csv_stream(db, owner, '', workspace, '', FILTERS)
        chunks = [next(stream), next(stream)]
        db.rollback()
        _insert(app, workspace, 'evt_35_2_03a', 'tgt-small', SAME_TIME)
        chunks.extend(stream)
        records = parse_export(b''.join(chunks))
    targets = [row[4] for row in records[1:]]
    assert len(targets) == len(set(targets))
    assert len(records) - 1 == expected_before + 1
    assert {f'tgt-{index}' for index in range(5)} <= set(targets)
    assert 'tgt-small' in set(targets)


def test_audit_export_snapshot_backdated_insert_included(app, admin, workspace, monkeypatch):
    """显式回填旧时间戳的中途写入进入本次文件（已核实的边界语义）：
    回填事件的 created_at 早于快照上界，(created_at, id) 不超出上界，
    游标按 (created_at DESC, id ASC) 也会按序取到它，因此进入本次文件。
    生产上 created_at 由服务端写入时默认取当前时间，回填需显式写旧时间戳。"""
    seed_fixed_ids(app, workspace, 5)
    monkeypatch.setattr(reports, 'AUDIT_EXPORT_PAGE_SIZE', 2)
    with app.state.sessions() as db:
        expected_before = len(db.scalars(select(AuditEvent).where(AuditEvent.workspace_id == workspace)).all())
        owner = db.scalar(select(User).where(User.account == 'owner'))
        stream = reports.audit_csv_stream(db, owner, '', workspace, '', FILTERS)
        chunks = [next(stream), next(stream)]
        db.rollback()
        _insert(app, workspace, 'evt_36_2_back', 'tgt-backdated',
                datetime(2026, 11, 20, 16, tzinfo=timezone.utc))
        chunks.extend(stream)
        records = parse_export(b''.join(chunks))
    targets = [row[4] for row in records[1:]]
    assert len(targets) == len(set(targets))
    assert len(records) - 1 == expected_before + 1
    assert {f'tgt-{index}' for index in range(5)} <= set(targets)
    assert 'tgt-backdated' in set(targets)
