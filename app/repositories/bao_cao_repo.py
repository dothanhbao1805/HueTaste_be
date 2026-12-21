import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.constants import NGUONG_CAN_XEM_XET, KetQuaChiTietBaoCao, TrangThaiBaoCao
from app.models.bao_cao import BaoCao
from app.models.chi_tiet_bao_cao import ChiTietBaoCao
from app.models.dia_diem import DiaDiem
from app.models.mon_an import MonAn


def create(db: Session, **fields) -> BaoCao:
    bc = BaoCao(**fields)
    db.add(bc)
    db.flush()
    return bc


def add_chi_tiet(db: Session, id_bao_cao: uuid.UUID, ids_mon: list[uuid.UUID]) -> None:
    db.add_all(
        ChiTietBaoCao(idBaoCao=id_bao_cao, idMonAn=m, ketQuaXuLy=KetQuaChiTietBaoCao.CHO_XU_LY.value)
        for m in ids_mon
    )
    db.flush()


def get_by_id(db: Session, id_bao_cao: uuid.UUID, *, khoa: bool = False) -> BaoCao | None:
    return db.get(BaoCao, id_bao_cao, with_for_update=khoa, populate_existing=khoa)


def nguoi_dang_cho(db: Session, id_dia_diem: uuid.UUID) -> set[uuid.UUID]:
    # Đọc bản mới nhất sau khi khóa quán, kể cả với MySQL REPEATABLE READ.
    stmt = select(BaoCao.idNguoiDung).where(
        BaoCao.idDiaDiem == id_dia_diem, BaoCao.trangThai == TrangThaiBaoCao.CHO_XU_LY
    ).with_for_update()
    return set(db.scalars(stmt))


def _theo_quan():
    return (
        select(
            BaoCao.idDiaDiem,
            func.count(BaoCao.idNguoiDung.distinct()).label("soNguoiBaoCao"),
            func.max(BaoCao.ngayTao).label("moiNhat"),
        )
        .where(BaoCao.trangThai == TrangThaiBaoCao.CHO_XU_LY)
        .group_by(BaoCao.idDiaDiem)
    )


def dem_theo_quan(db: Session, ids: set[uuid.UUID]) -> dict[uuid.UUID, int]:
    if not ids:
        return {}
    return {row.idDiaDiem: row.soNguoiBaoCao for row in db.execute(_theo_quan().where(BaoCao.idDiaDiem.in_(ids)))}


def _can_xem_xet():
    return _theo_quan().having(func.count(BaoCao.idNguoiDung.distinct()) >= NGUONG_CAN_XEM_XET).subquery()


def can_xem_xet(db: Session, q: str, page: int, size: int):
    nhom = _can_xem_xet()
    stmt = select(
        DiaDiem.idDiaDiem, DiaDiem.tenDiaDiem, DiaDiem.trangThai, nhom.c.soNguoiBaoCao, nhom.c.moiNhat
    ).join(nhom, nhom.c.idDiaDiem == DiaDiem.idDiaDiem)
    if q:
        stmt = stmt.where(DiaDiem.tenDiaDiem.icontains(q, autoescape=True))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    stmt = stmt.order_by(nhom.c.soNguoiBaoCao.desc(), nhom.c.moiNhat.desc(), DiaDiem.idDiaDiem)
    return db.execute(stmt.offset((page - 1) * size).limit(size)).mappings().all(), total


def thong_ke(db: Session) -> dict[str, int]:
    counts = dict(db.execute(select(BaoCao.trangThai, func.count()).group_by(BaoCao.trangThai)).all())
    return {
        "soChoXuLy": counts.get(TrangThaiBaoCao.CHO_XU_LY, 0),
        "soDaXuLy": counts.get(TrangThaiBaoCao.DA_XU_LY, 0),
        "soQuanCanXemXet": db.scalar(select(func.count()).select_from(_can_xem_xet())) or 0,
    }


def search(
    db: Session,
    *,
    id_nguoi_dung: uuid.UUID | None = None,
    trang_thai: str | None = None,
    id_dia_diem: uuid.UUID | None = None,
    q: str = "",
    uu_tien: bool = True,
    page: int,
    size: int,
) -> tuple[list[BaoCao], int]:
    dieu_kien = []
    if id_nguoi_dung:
        dieu_kien.append(BaoCao.idNguoiDung == id_nguoi_dung)
    if id_dia_diem:
        dieu_kien.append(BaoCao.idDiaDiem == id_dia_diem)
    if q:
        dieu_kien.append(BaoCao.idDiaDiem.in_(
            select(DiaDiem.idDiaDiem).where(DiaDiem.tenDiaDiem.icontains(q, autoescape=True))
        ))
    if trang_thai:
        dieu_kien.append(BaoCao.trangThai == trang_thai)
    total = db.scalar(select(func.count()).select_from(BaoCao).where(*dieu_kien)) or 0
    stmt = select(BaoCao).where(*dieu_kien)
    if uu_tien and trang_thai == TrangThaiBaoCao.CHO_XU_LY and not id_dia_diem:
        nhom = _can_xem_xet()
        stmt = stmt.outerjoin(nhom, nhom.c.idDiaDiem == BaoCao.idDiaDiem).order_by(
            nhom.c.idDiaDiem.is_(None), nhom.c.soNguoiBaoCao.desc()
        )
    stmt = (
        stmt.order_by(BaoCao.ngayTao.desc(), BaoCao.idBaoCao)
        .offset((page - 1) * size)
        .limit(size)
    )
    return list(db.scalars(stmt).all()), total


def chi_tiet_of(db: Session, ids_bao_cao: list[uuid.UUID]) -> dict[uuid.UUID, list[tuple[ChiTietBaoCao, MonAn]]]:
    if not ids_bao_cao:
        return {}
    stmt = (
        select(ChiTietBaoCao, MonAn)
        .join(MonAn, MonAn.idMonAn == ChiTietBaoCao.idMonAn)
        .where(ChiTietBaoCao.idBaoCao.in_(ids_bao_cao))
        .order_by(MonAn.tenMon)
    )
    ket_qua: dict[uuid.UUID, list[tuple[ChiTietBaoCao, MonAn]]] = {}
    for ct, mon in db.execute(stmt).all():
        ket_qua.setdefault(ct.idBaoCao, []).append((ct, mon))
    return ket_qua


def mon_bi_go(db: Session, id_mon: uuid.UUID, id_dia_diem: uuid.UUID) -> bool:
    """Admin đã xác nhận món này ở quán này là VI_PHAM -> pipeline không gắn lại."""
    stmt = (
        select(ChiTietBaoCao.idChiTietBaoCao)
        .join(BaoCao, BaoCao.idBaoCao == ChiTietBaoCao.idBaoCao)
        .where(
            BaoCao.idDiaDiem == id_dia_diem,
            ChiTietBaoCao.idMonAn == id_mon,
            ChiTietBaoCao.ketQuaXuLy == KetQuaChiTietBaoCao.VI_PHAM.value,
        )
        .limit(1)
    )
    return db.scalar(stmt) is not None


def dem_cho_xu_ly(db: Session) -> int:
    stmt = select(func.count()).select_from(BaoCao).where(BaoCao.trangThai == TrangThaiBaoCao.CHO_XU_LY.value)
    return db.scalar(stmt) or 0
