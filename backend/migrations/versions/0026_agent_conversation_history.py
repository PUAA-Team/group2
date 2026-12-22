"""Page durable assistant conversation receipts independently of model context."""
from alembic import context, op
import sqlalchemy as sa

revision = "0026_agent_conversation_history"
down_revision = "0025_adaptive_agent_runs"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "agent_conversation_history",
        sa.Column("run_id", sa.String(40), sa.ForeignKey("adaptive_agent_runs.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("sequence", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
    )


def downgrade():
    # The previous schema cannot represent the complete messages and receipts.
    if op.get_bind().execute(sa.text("SELECT 1 FROM agent_conversation_history LIMIT 1")).first():
        raise RuntimeError("旧版不能保留完整会话记录，请保留备份并恢复旧版数据库快照")
    if context.get_revision_argument() not in (down_revision, "-1"):
        # SQLite DDL is not rolled back by a later policy rejection.
        op.get_context().script.get_revision(down_revision).module.assert_can_downgrade()
    op.drop_table("agent_conversation_history")
