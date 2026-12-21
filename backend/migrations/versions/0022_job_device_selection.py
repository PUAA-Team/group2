"""Preserve optional stable GPU selection on a real training job."""
import sqlalchemy as sa
from alembic import op

revision = "0022_job_device_selection"
down_revision = "0021_agent_connections"
branch_labels = None
depends_on = None


def upgrade():
    if op.get_bind().dialect.name == "sqlite":
        # Dropping/recreating jobs fails when the existing job_submissions and
        # executions reference queued/running jobs; a nullable inline FK is
        # legal here and preserves rows with foreign-key enforcement enabled.
        op.execute("ALTER TABLE jobs ADD COLUMN device_id VARCHAR(40) "
                   "CONSTRAINT fk_jobs_device_id REFERENCES compute_devices(id)")
    else:
        op.add_column("jobs", sa.Column("device_id", sa.String(40),
            sa.ForeignKey("compute_devices.id", name="fk_jobs_device_id"), nullable=True))
    op.create_index("ix_jobs_device_id", "jobs", ["device_id"])


def downgrade():
    # Older code cannot preserve explicit routing for a queued job.
    if op.get_bind().execute(sa.text(
        "SELECT 1 FROM jobs WHERE device_id IS NOT NULL AND status IN ('draft', 'queued') LIMIT 1"
    )).first():
        raise RuntimeError("请先处理指定显卡的草稿与排队任务，再回退架构")
    op.drop_index("ix_jobs_device_id", table_name="jobs")
    if op.get_bind().dialect.name != "sqlite":
        op.drop_constraint("fk_jobs_device_id", "jobs", type_="foreignkey")
    op.drop_column("jobs", "device_id")
