"""任务提交限流：记录成功入队的提交，支持单用户滚动一分钟计数。"""
from alembic import op
import sqlalchemy as sa

revision = "0018_job_submit_rate_limit"
down_revision = "0017_workspace_governance"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "job_submissions",
        sa.Column("id", sa.String(length=40), primary_key=True),
        sa.Column("user_id", sa.String(length=40), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("job_id", sa.String(length=40), sa.ForeignKey("jobs.id"), nullable=False, unique=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_job_submissions_user_id", "job_submissions", ["user_id"])
    op.create_index("ix_job_submissions_user_submitted_at", "job_submissions", ["user_id", "submitted_at"])


def downgrade():
    op.drop_index("ix_job_submissions_user_submitted_at", table_name="job_submissions")
    op.drop_index("ix_job_submissions_user_id", table_name="job_submissions")
    op.drop_table("job_submissions")
