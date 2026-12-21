"""按工作空间、本人能力及目标持久化助手授权。"""
from alembic import op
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


def downgrade():
    op.drop_table("agent_authorizations")
