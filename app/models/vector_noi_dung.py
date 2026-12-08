import uuid
from datetime import datetime

from sqlalchemy import TIMESTAMP, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UUIDChar36


class VectorNoiDung(Base):
    """Vector embedding của một món hoặc một quán, dùng cho tìm kiếm theo nghĩa (RAG, migration 0010, ngoài tài liệu gốc).

    Đúng 1 trong idMonAn/idDiaDiem có giá trị. `maBam` = sha256 của `noiDungNhung`: nội dung không đổi thì không gọi
    API nhúng lại. `vector` là JSON mảng số thực đã chuẩn hoá độ dài 1, nên cosine = tích vô hướng.
    """

    __tablename__ = "VectorNoiDung"
    __table_args__ = (
        UniqueConstraint("idMonAn", name="uq_vector_monan"),
        UniqueConstraint("idDiaDiem", name="uq_vector_diadiem"),
    )

    idVectorNoiDung: Mapped[uuid.UUID] = mapped_column(UUIDChar36, primary_key=True, default=uuid.uuid4)
    idMonAn: Mapped[uuid.UUID | None] = mapped_column(
        UUIDChar36,
        ForeignKey("MonAn.idMonAn", name="fk_vector_monan", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=True,
    )
    idDiaDiem: Mapped[uuid.UUID | None] = mapped_column(
        UUIDChar36,
        ForeignKey("DiaDiem.idDiaDiem", name="fk_vector_diadiem", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=True,
    )
    noiDungNhung: Mapped[str] = mapped_column(Text, nullable=False)
    maBam: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    vector: Mapped[str] = mapped_column(Text, nullable=False)
    ngayCapNhat: Mapped[datetime] = mapped_column(
        TIMESTAMP, nullable=False, server_default=func.now(), onupdate=func.now()
    )
