"""Lưu bằng chứng quán bán món. Liên kết cũ chưa được xác minh."""
import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("MonAnDiaDiem", sa.Column("daXacMinh", sa.Boolean(), nullable=False, server_default=sa.text("0")))
    op.add_column("MonAnDiaDiem", sa.Column("nguonXacMinh", sa.Text()))
    op.add_column("MonAnDiaDiem", sa.Column("noiDungXacMinh", sa.Text()))
    op.add_column("MonAnDiaDiem", sa.Column("ngayXacMinh", sa.DateTime()))


def downgrade():
    for name in ("ngayXacMinh", "noiDungXacMinh", "nguonXacMinh", "daXacMinh"):
        op.drop_column("MonAnDiaDiem", name)
