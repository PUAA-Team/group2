"""注册邀请撤销时间戳（stage 23-2 工作空间邀请闭环）。

给 user_invitations 增加 revoked_at：管理员签发注册邀请后可在用完或过期
前主动作废；注册时已撤销的邀请码按无效处理，与已使用、已过期同等拒绝。
历史行全部为 NULL（未撤销），无需回填。

SQLite 与 PostgreSQL 均为加列，无需重建已有表。
"""
from alembic import op
import sqlalchemy as sa

revision = '0019_invitation_revoked_at'
down_revision = '0018_execution_started'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("user_invitations", sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column("user_invitations", "revoked_at")
