# Stage 35-2 审计导出快照一致性（29-5 残留）：导出开始时先取快照上界
# （当时最大的 (created_at, id)），游标循环只导出不超出上界的行，本次文件
# 即为起步时刻的一致快照；不再是“快照 + 其后按序出现的新行”语义。
import csv
import io
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from model_platform.database import new_id
from model_platform.models import AuditEvent, User
from model_platform.services import reports
from test_stage29_5_audit_export_cursor import parse_export, seed

FILTERS = {'creator': '', 'action': '', 'object_type': '', 'created_from': None, 'created_to': None}
# 种子时间戳必须晚于夹具事件：workspace 夹具创建时按当前时间写一条
# workspaces.create 审计事件。原先写死 2026-12-01 16:00，一旦实际跑测时间
# 超过该时刻，快照上界就变成夹具事件（比种子新），同时间戳中途写入的事件
# 不再被上界排除，test_audit_export_snapshot_same_timestamp_insert_excluded
# 变红（2026-12-02 00:xx CST 实测失败，61-5 改动无关、干净基线同样失败）。
# 改为相对当前时间 +1 天，种子恒为流开始时最新的事件组，断言口径不变。
SAME_TIME = (datetime.now(timezone.utc) + timedelta(days=1)).replace(microsecond=0)


def seed_fixed_ids(app, workspace, count=5):
    """写入 count 条同时间戳、id 确定的审计事件（时间取 2026-12-01，比夹具
    事件更新，快照上界即为本批种子；id 固定是为了让同时间戳中途写入事件的
    排序位置确定——new_id 随机时新事件的 id 排序位置不确定）。"""
    with app.state.sessions() as db:
        owner = db.scalar(select(User).where(User.account == 'owner'))
        for index in range(count):
            action = 'datasets.create' if index % 2 == 0 else 'users.create'
            event = AuditEvent(id=f'evt_35_2_{index:02d}', actor_id=owner.id, workspace_id=workspace,
                               action=action, target_id=f'tgt-{index}', created_at=SAME_TIME)
            db.add(event)
        db.commit()


def _insert(app, workspace, event_id, target, created_at, action='datasets.create'):
    with app.state.sessions() as insert_db:
        owner = insert_db.scalar(select(User).where(User.account == 'owner'))
        insert_db.add(AuditEvent(id=event_id, actor_id=owner.id, workspace_id=workspace,
                                 action=action, target_id=target, created_at=created_at))
        insert_db.commit()


def test_audit_export_snapshot_new_event_inserted_mid_export(app, admin, workspace, monkeypatch):
    """导出中途插入新事件不进入本次文件：新事件时间最新、排在游标之前，
    游标与快照上界都把它排除在外；起步前已有的事件恰好各出现一次。"""
    seed(app, workspace, 7)
    monkeypatch.setattr(reports, 'AUDIT_EXPORT_PAGE_SIZE', 2)
    with app.state.sessions() as db:
        before = len(db.scalars(select(AuditEvent).where(AuditEvent.action == 'audit.export')).all())
        expected_before = len(db.scalars(select(AuditEvent).where(AuditEvent.workspace_id == workspace)).all())
        owner = db.scalar(select(User).where(User.account == 'owner'))
        stream = reports.audit_csv_stream(db, owner, '', workspace, '', FILTERS)
        chunks = [next(stream), next(stream)]
        # 结束当前读事务，让下一页查询看到随后提交的新事件（SQLite 快照隔离下同一事务看不到新提交）
        db.rollback()
        _insert(app, workspace, new_id('evt'), 'tgt-new', datetime(2026, 11, 20, 16, tzinfo=timezone.utc))
        chunks.extend(stream)
        records = parse_export(b''.join(chunks))
    assert records[0] == ['时间', '操作', '操作者', '工作空间', '目标', '结果', '错误码', '请求编号']
    targets = [row[4] for row in records[1:]]
    assert len(targets) == len(set(targets))
    assert len(records) - 1 == expected_before
    assert {f'tgt-{index}' for index in range(7)} <= set(targets)
    assert 'tgt-new' not in set(targets)
    assert 'audit.export' not in {row[1] for row in records[1:]}
    with app.state.sessions() as db:
        after = len(db.scalars(select(AuditEvent).where(AuditEvent.action == 'audit.export')).all())
    assert after == before + 1


def test_audit_export_snapshot_same_timestamp_insert_excluded(app, admin, workspace, monkeypatch):
    """同时间戳事件快照边界不重不漏：种子时间全相同；中途写入同时间戳且
    id 更大的事件，旧实现会随游标按序出现（它排在游标之后），新实现被
    快照上界排除——上界 id 是该时间戳组里最大的既有 id。"""
    seed_fixed_ids(app, workspace, 5)
    monkeypatch.setattr(reports, 'AUDIT_EXPORT_PAGE_SIZE', 2)
    with app.state.sessions() as db:
        expected_before = len(db.scalars(select(AuditEvent).where(AuditEvent.workspace_id == workspace)).all())
        owner = db.scalar(select(User).where(User.account == 'owner'))
        stream = reports.audit_csv_stream(db, owner, '', workspace, '', FILTERS)
        chunks = [next(stream), next(stream)]
        db.rollback()
        _insert(app, workspace, 'evt_35_2_99', 'tgt-new', SAME_TIME)
        chunks.extend(stream)
        records = parse_export(b''.join(chunks))
    targets = [row[4] for row in records[1:]]
    assert len(targets) == len(set(targets))
    assert len(records) - 1 == expected_before
    assert {f'tgt-{index}' for index in range(5)} <= set(targets)
    assert 'tgt-new' not in set(targets)


def test_audit_export_snapshot_object_type_filter(app, admin, workspace, monkeypatch):
    """对象类型筛选快照对照：上界按同一筛选口径取，中途写入的同类同时间戳
    事件也不进入本次文件；导出只含该类型的起步前事件。"""
    seed_fixed_ids(app, workspace, 5)
    monkeypatch.setattr(reports, 'AUDIT_EXPORT_PAGE_SIZE', 2)
    filters = {**FILTERS, 'object_type': 'datasets'}
    with app.state.sessions() as db:
        owner = db.scalar(select(User).where(User.account == 'owner'))
        stream = reports.audit_csv_stream(db, owner, '', workspace, '', filters)
        chunks = [next(stream), next(stream)]
        db.rollback()
        _insert(app, workspace, 'evt_35_2_99', 'tgt-new', SAME_TIME)
        chunks.extend(stream)
        records = parse_export(b''.join(chunks))
    assert {row[1] for row in records[1:]} == {'datasets.create'}
    targets = [row[4] for row in records[1:]]
    assert len(targets) == len(set(targets))
    assert {f'tgt-{index}' for index in (0, 2, 4)} <= set(targets)
    assert 'tgt-new' not in set(targets)
