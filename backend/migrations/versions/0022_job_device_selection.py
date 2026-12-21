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


def assert_can_downgrade():
    # Older code cannot preserve explicit routing for a queued job.
    if op.get_bind().execute(sa.text(
        "SELECT 1 FROM jobs WHERE device_id IS NOT NULL AND status IN ('draft', 'queued') LIMIT 1"
    )).first():
        raise RuntimeError("请先处理指定显卡的草稿与排队任务，再回退架构")
    # The old application ignores type rules, so retaining the newer database
    # while rolling back must not silently broaden users' training permissions.
    type_rules = {f"training.type.{name}.write" for name in
                  ("text_classification", "image_classification", "llm_sft")}
    for table_name in ("users", "user_groups"):
        table = sa.table(table_name, sa.column("allow_actions", sa.JSON), sa.column("deny_actions", sa.JSON))
        for allow, deny in op.get_bind().execute(sa.select(table.c.allow_actions, table.c.deny_actions)):
            scope = type_rules.intersection(allow or [])
            if type_rules.intersection(deny or []) or (scope and scope != type_rules):
                raise RuntimeError("旧版本不能执行训练类型授权，请按预部署快照方案恢复，不可静默扩大权限")


def downgrade():
    assert_can_downgrade()
    op.drop_index("ix_jobs_device_id", table_name="jobs")
    if op.get_bind().dialect.name != "sqlite":
        op.drop_constraint("fk_jobs_device_id", "jobs", type_="foreignkey")
    op.drop_column("jobs", "device_id")
