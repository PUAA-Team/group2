"""可抢占训练与课程级多卡/Mock 调度字段。"""
from alembic import op
import sqlalchemy as sa

revision = "0020_job_preemption_and_mock"
down_revision = "0019_jobs_dispatch_index"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("jobs") as batch:
        batch.add_column(sa.Column("preempted_by", sa.String(length=40), nullable=True))
        batch.add_column(sa.Column("gpu_count", sa.Integer(), nullable=False, server_default="1"))
        batch.add_column(sa.Column("mock", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    with op.batch_alter_table("jobs") as batch:
        batch.drop_column("mock")
        batch.drop_column("gpu_count")
        batch.drop_column("preempted_by")
