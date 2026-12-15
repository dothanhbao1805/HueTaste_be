"""Chế độ ăn chuẩn và lựa chọn ăn chay độc lập với từng bữa."""
import uuid

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    db = op.get_bind()
    diets = sa.table("CheDoAn", sa.column("idCheDoAn"), sa.column("tenCheDo"))
    for name in ("Ăn chay", "Ít dầu mỡ", "Ít đường", "Không hải sản"):
        if not db.scalar(sa.select(diets.c.idCheDoAn).where(sa.func.lower(diets.c.tenCheDo) == name.lower())):
            db.execute(diets.insert().values(idCheDoAn=str(uuid.uuid4()), tenCheDo=name))

    # Chỉ xác nhận công thức đã rà soát, không suy đoán từ tên món.
    diet_id = db.scalar(sa.select(diets.c.idCheDoAn).where(sa.func.lower(diets.c.tenCheDo) == "ăn chay"))
    ingredients = {"đậu xanh", "muối", "đường", "nước cốt dừa", "hạt sen", "nhãn lồng"}
    for dish in db.scalars(sa.text("SELECT idMonAn FROM MonAn WHERE tenMon = 'Chè hạt sen bọc nhãn lồng'")).all():
        names = db.scalars(sa.text(
            "SELECT n.tenNguyenLieu FROM MonAnNguyenLieu l JOIN NguyenLieu n USING (idNguyenLieu) "
            "WHERE l.idMonAn = :dish"
        ), {"dish": dish})
        if {n.strip().lower() for n in names} != ingredients:
            continue
        params = {"dish": dish, "diet": diet_id}
        if not db.scalar(sa.text("SELECT 1 FROM MonAnCheDoAn WHERE idMonAn=:dish AND idCheDoAn=:diet"), params):
            db.execute(sa.text(
                "INSERT INTO MonAnCheDoAn (idMonAnCheDoAn, idMonAn, idCheDoAn) VALUES (:id, :dish, :diet)"
            ), dict(params, id=str(uuid.uuid4())))

    op.create_table(
        "AnChayTheoNgay",
        sa.Column("idNguoiDung", sa.CHAR(36), sa.ForeignKey("NguoiDung.idNguoiDung", ondelete="CASCADE",
                                                          onupdate="CASCADE"), primary_key=True),
        sa.Column("ngay", sa.Date(), primary_key=True),
        mysql_engine="InnoDB",
    )


def downgrade() -> None:
    # Giữ các chế độ và liên kết vì người dùng có thể đã chọn chúng.
    op.drop_table("AnChayTheoNgay")
