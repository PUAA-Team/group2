"""调度候选复合索引：匹配领取顺序，避免超长队列分批查询重复排序。"""
from alembic import op

revision = "0019_jobs_dispatch_index"
down_revision = "0018_job_submit_rate_limit"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        "CREATE INDEX ix_jobs_dispatch_order ON jobs "
        "(workspace_id, status, priority DESC, created_at, id)"
    )


def downgrade():
    op.execute("DROP INDEX ix_jobs_dispatch_order")
