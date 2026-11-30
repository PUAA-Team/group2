"""会话活跃信息（stage 24-4 会话管理面）。

给 sessions 增加 last_active_at / client_ip / client_agent：管理员在会话
管理面需要看到每个在线会话的登录时间、最后活跃时间与客户端标识（登录
IP 与 User-Agent），只凭原有的 created_at / expires_at 无法呈现。

历史行 last_active_at 按 created_at 回填（此前未记录活跃时间，登录时间
是最接近的下界）；client_ip / client_agent 历史行留空，只对新登录记录。

SQLite 与 PostgreSQL 均为加列，无需重建已有表。
"""
from alembic import op
import sqlalchemy as sa

revision = '0020_session_activity'
down_revision = '0019_invitation_revoked_at'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("sessions", sa.Column("last_active_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("sessions", sa.Column("client_ip", sa.String(64), nullable=True))
    op.add_column("sessions", sa.Column("client_agent", sa.String(300), nullable=True))
    op.execute("UPDATE sessions SET last_active_at = created_at WHERE last_active_at IS NULL")


def downgrade():
    op.drop_column("sessions", "client_agent")
    op.drop_column("sessions", "client_ip")
    op.drop_column("sessions", "last_active_at")
