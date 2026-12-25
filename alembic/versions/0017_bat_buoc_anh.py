"""Bản ghi active phải có ảnh bìa. Bổ sung ảnh cũ trước khi nâng cấp."""
from alembic import op
import sqlalchemy as sa

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

_TABLES = ("MonAn", "DiaDiem")
_CHECK = "trangThai <> 'active' OR (hinhAnh IS NOT NULL AND CHAR_LENGTH(TRIM(hinhAnh)) > 0)"


def upgrade():
    # MySQL tự commit DDL. Kiểm tra cả hai bảng trước khi thay đổi bảng đầu tiên.
    if not op.get_context().as_sql:
        for table in _TABLES:
            if op.get_bind().scalar(sa.text(f"SELECT 1 FROM `{table}` WHERE NOT ({_CHECK}) LIMIT 1")):
                raise RuntimeError(f"{table} còn bản ghi active thiếu ảnh. Chạy scripts.bo_sung_anh trước.")
    for table in _TABLES:
        op.create_check_constraint(f"ck_{table}_active_anh", table, _CHECK)


def downgrade():
    for table in reversed(_TABLES):
        op.drop_constraint(f"ck_{table}_active_anh", table, type_="check")
