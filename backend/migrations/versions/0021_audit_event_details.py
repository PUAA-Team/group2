"""审计事件详情（stage 32-5 清理失败记录持久化）。

给 audit_events 增加 details（JSON，可空）：存储对账清理把失败清单
（文件 storage_key、异常类型与原因摘要）与清理计数记入最近一次
storage.reconcile 审计事件的详情里，对账页进页时读回最近一次失败
记录展示，刷新页面后仍可见，不再只依赖当次会话内存。

历史审计事件 details 留空（只对新清理记录）；SQLite 与 PostgreSQL
均为加列，无需重建已有表。
"""
from alembic import op
import sqlalchemy as sa

revision = '0021_audit_event_details'
down_revision = '0020_session_activity'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("audit_events", sa.Column("details", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("audit_events", "details")
