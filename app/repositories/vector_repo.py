import uuid
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.constants import TrangThaiNoiDung
from app.models.che_do_an import CheDoAn
from app.models.danh_muc_mon_an import DanhMucMonAn
from app.models.dia_diem import DiaDiem
from app.models.mon_an import MonAn
from app.models.mon_an_che_do_an import MonAnCheDoAn
from app.models.mon_an_dia_diem import MonAnDiaDiem
from app.models.mon_an_nguyen_lieu import MonAnNguyenLieu
from app.models.nguyen_lieu import NguyenLieu
from app.models.vector_noi_dung import VectorNoiDung

_ACTIVE = TrangThaiNoiDung.ACTIVE.value


def list_tat_ca(db: Session) -> list[VectorNoiDung]:
    return list(db.scalars(select(VectorNoiDung)).all())


def create(db: Session, **fields) -> VectorNoiDung:
    vec = VectorNoiDung(**fields)
    db.add(vec)
    db.flush()
    return vec


def mon_kem_vector(db: Session) -> list[tuple[MonAn, VectorNoiDung]]:
    """Món đang hiển thị và vector của nó (món ẩn/chưa xác minh không bao giờ được chatbot trả về)."""
    stmt = (
        select(MonAn, VectorNoiDung)
        .join(VectorNoiDung, VectorNoiDung.idMonAn == MonAn.idMonAn)
        .where(MonAn.trangThai == _ACTIVE)
    )
    return [(r[0], r[1]) for r in db.execute(stmt).all()]


def quan_kem_vector(db: Session) -> list[tuple[DiaDiem, VectorNoiDung]]:
    stmt = (
        select(DiaDiem, VectorNoiDung)
        .join(VectorNoiDung, VectorNoiDung.idDiaDiem == DiaDiem.idDiaDiem)
        .where(DiaDiem.trangThai == _ACTIVE)
    )
    return [(r[0], r[1]) for r in db.execute(stmt).all()]


def list_quan_active(db: Session) -> list[DiaDiem]:
    return list(db.scalars(select(DiaDiem).where(DiaDiem.trangThai == _ACTIVE)).all())


# ------------------------------------------------- dữ liệu để ghép đoạn văn đem nhúng (mỗi loại một truy vấn)

def ten_danh_muc(db: Session) -> dict[uuid.UUID, str]:
    return {r[0]: r[1] for r in db.execute(select(DanhMucMonAn.idDanhMucMonAn, DanhMucMonAn.tenDanhMuc)).all()}


def nguyen_lieu_theo_mon(db: Session) -> dict[uuid.UUID, list[str]]:
    out: dict[uuid.UUID, list[str]] = defaultdict(list)
    stmt = (
        select(MonAnNguyenLieu.idMonAn, NguyenLieu.tenNguyenLieu)
        .join(NguyenLieu, NguyenLieu.idNguyenLieu == MonAnNguyenLieu.idNguyenLieu)
        .order_by(MonAnNguyenLieu.laThanhPhanChinh.desc(), NguyenLieu.tenNguyenLieu)
    )
    for id_mon, ten in db.execute(stmt).all():
        out[id_mon].append(ten)
    return out


def che_do_an_theo_mon(db: Session) -> dict[uuid.UUID, list[str]]:
    out: dict[uuid.UUID, list[str]] = defaultdict(list)
    stmt = (
        select(MonAnCheDoAn.idMonAn, CheDoAn.tenCheDo)
        .join(CheDoAn, CheDoAn.idCheDoAn == MonAnCheDoAn.idCheDoAn)
        .order_by(CheDoAn.tenCheDo)
    )
    for id_mon, ten in db.execute(stmt).all():
        out[id_mon].append(ten)
    return out


def mon_theo_quan(db: Session) -> dict[uuid.UUID, list[str]]:
    """Tên các món active mỗi quán bán, món đặc trưng đứng trước."""
    out: dict[uuid.UUID, list[str]] = defaultdict(list)
    stmt = (
        select(MonAnDiaDiem.idDiaDiem, MonAn.tenMon)
        .join(MonAn, MonAn.idMonAn == MonAnDiaDiem.idMonAn)
        .where(MonAn.trangThai == _ACTIVE)
        .order_by(MonAnDiaDiem.laMonDacTrung.desc(), MonAn.tenMon)
    )
    for id_dd, ten in db.execute(stmt).all():
        out[id_dd].append(ten)
    return out
