"""Owner-scoped checkpoints for model-selected experiment tool calls."""
from alembic import context, op
import sqlalchemy as sa

revision = "0025_adaptive_agent_runs"
down_revision = "0024_agent_workflows"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "adaptive_agent_runs",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("workspace_id", sa.String(40), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor_id", sa.String(40), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("request_key", sa.String(64), nullable=False),
        sa.Column("goal", sa.String(800), nullable=False),
        sa.Column("connection_id", sa.String(40), nullable=False),
        sa.Column("state", sa.String(24), nullable=False),
        sa.Column("next_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("round_count", sa.Integer(), nullable=False),
        sa.Column("memory", sa.JSON(), nullable=False),
        sa.Column("pending", sa.JSON(), nullable=False),
        sa.Column("trace", sa.JSON(), nullable=False),
        sa.Column("active_request_id", sa.String(40), nullable=True),
        sa.Column("workflow_id", sa.String(40), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.UniqueConstraint("workspace_id", "actor_id", "request_key", name="uq_adaptive_agent_key"),
    )
    op.create_index("ix_adaptive_agent_runs_created_at", "adaptive_agent_runs", ["created_at"])
    op.create_index("ix_adaptive_agent_owner", "adaptive_agent_runs", ["workspace_id", "actor_id", "created_at"])
    op.create_index("ix_adaptive_agent_due", "adaptive_agent_runs", ["state", "next_at"])


def assert_can_downgrade():
    conn = op.get_bind()
    if conn.execute(sa.text("SELECT 1 FROM adaptive_agent_runs WHERE state NOT IN ('done','failed','cancelled') LIMIT 1")).first():
        raise RuntimeError("请先结束进行中的智能体执行")
    target = context.get_revision_argument()
    if target not in (down_revision, "-1"):
        if conn.execute(sa.text("SELECT 1 FROM agent_workflows WHERE state IN ('runnable','approval','waiting','fetching') LIMIT 1")).first():
            raise RuntimeError("请先结束进行中的助手工作流")
        script = op.get_context().script
        if target not in ("0023_agent_authorizations", "-2"):
            script.get_revision("0023_agent_authorizations").module.assert_can_downgrade()
        if target not in ("0023_agent_authorizations", "0022_job_device_selection", "-2", "-3"):
            script.get_revision("0022_job_device_selection").module.assert_can_downgrade()


def downgrade():
    assert_can_downgrade()
    op.drop_table("adaptive_agent_runs")
