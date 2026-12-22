"""Durable, owner-scoped assistant experiment workflow checkpoints."""
from alembic import context, op
import sqlalchemy as sa

revision = "0024_agent_workflows"
down_revision = "0023_agent_authorizations"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "agent_workflows",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("workspace_id", sa.String(40), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor_id", sa.String(40), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("request_key", sa.String(64), nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("step", sa.String(24), nullable=False),
        sa.Column("next_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("plan", sa.JSON(), nullable=False),
        sa.Column("context", sa.JSON(), nullable=False),
        sa.Column("approval", sa.JSON(), nullable=False),
        sa.Column("trace", sa.JSON(), nullable=False),
        sa.Column("error", sa.JSON(), nullable=False),
        sa.Column("retries", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.UniqueConstraint("workspace_id", "actor_id", "request_key", name="uq_agent_workflow_request"),
    )
    op.create_index("ix_agent_workflows_created_at", "agent_workflows", ["created_at"])
    op.create_index("ix_agent_workflow_due", "agent_workflows", ["state", "next_at"])
    op.create_index("ix_agent_workflow_owner", "agent_workflows", ["workspace_id", "actor_id", "created_at"])


def downgrade():
    if op.get_bind().execute(sa.text(
        "SELECT 1 FROM agent_workflows WHERE state IN ('runnable','approval','waiting','fetching') LIMIT 1"
    )).first():
        raise RuntimeError("请先结束进行中的助手工作流")
    if context.get_revision_argument() not in (down_revision, "-1"):
        script = op.get_context().script
        script.get_revision(down_revision).module.assert_can_downgrade()
        if context.get_revision_argument() not in ("0022_job_device_selection", "-2"):
            script.get_revision("0022_job_device_selection").module.assert_can_downgrade()
    op.drop_table("agent_workflows")
