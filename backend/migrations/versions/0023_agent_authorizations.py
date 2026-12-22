"""按工作空间、本人能力及目标持久化助手授权。"""
from alembic import context, op
import sqlalchemy as sa

revision = "0023_agent_authorizations"
down_revision = "0022_job_device_selection"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "agent_authorizations",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("workspace_id", sa.String(40), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor_id", sa.String(40), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("operation", sa.String(32), nullable=False),
        sa.Column("target", sa.String(40), nullable=False),
        sa.Column("mode", sa.String(10), nullable=False),
        sa.Column("state", sa.String(10), nullable=False),
        sa.Column("nonce", sa.String(40), nullable=False),
        sa.Column("limit", sa.Integer(), nullable=False),
        sa.Column("target_revision", sa.Integer(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("workspace_id", "actor_id", "operation", "target", name="uq_agent_authorization_scope"),
    )


def assert_can_downgrade():
    conn = op.get_bind()
    if conn.execute(sa.text("SELECT 1 FROM agent_authorizations WHERE state IN ('active', 'pending') "
                            "AND (expires_at IS NULL OR expires_at > CURRENT_TIMESTAMP) LIMIT 1")).first():
        raise RuntimeError("请先撤销未结束的助手授权，避免旧版本忽略授权边界")


def downgrade():
    assert_can_downgrade()
    if context.get_revision_argument() not in (down_revision, "-1"):
        # SQLite 的 DDL 不能依赖事务回滚：先核对更早的权限边界，再删除此表。
        op.get_context().script.get_revision(down_revision).module.assert_can_downgrade()
    op.drop_table("agent_authorizations")
