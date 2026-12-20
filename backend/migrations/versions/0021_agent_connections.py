"""区分平台连接和每个成员在各个空间的训练助手连接。"""
from alembic import op
import sqlalchemy as sa

revision = "0021_agent_connections"
down_revision = "0020_job_preemption_and_mock"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("model_connections", sa.Column("personal_workspace_id", sa.String(40), nullable=True))
    op.create_index("uq_personal_agent", "model_connections", ["personal_workspace_id", "created_by"], unique=True)


def downgrade():
    # 旧版本无法隔离个人凭据。
    if op.get_bind().execute(sa.text(
        "SELECT 1 FROM model_connections WHERE personal_workspace_id IS NOT NULL AND secret_ref IS NOT NULL LIMIT 1"
    )).first():
        raise RuntimeError("请先移除个人模型凭据，避免旧版本将个人连接用作平台连接")
    op.drop_index("uq_personal_agent", table_name="model_connections")
    op.drop_column("model_connections", "personal_workspace_id")
