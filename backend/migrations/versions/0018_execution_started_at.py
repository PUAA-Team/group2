"""执行开始时间戳（dev-plan 20B-2 重写）。

给 executions 增加 started_at：Worker 上报 started 事件时记录真正的开始时间，
资源统计用 min(now, finished_at) - started_at 累计 GPU 预留时长（含运行中执行）。
历史行在升级时用 created_at 回填（执行创建即占用设备），started 事件未上报就
中途结束的执行同样回落到 created_at。

原 20B-2 的 0017 号已被 21a 的工作空间治理迁移占用（0017_workspace_governance），
本重写顺延为 0018，内容与原 0017_execution_started 相同。

SQLite 与 PostgreSQL 均为加列 + 回填，无需重建已有表。
"""
from alembic import op
import sqlalchemy as sa

revision = '0018_execution_started'
down_revision = '0017_workspace_governance'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("executions", sa.Column("started_at", sa.DateTime(timezone=True), nullable=True))
    op.execute(sa.text("UPDATE executions SET started_at = created_at WHERE started_at IS NULL"))


def downgrade():
    op.drop_column("executions", "started_at")
