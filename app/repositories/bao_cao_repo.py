import uuid

from datetime import timedelta

from sqlalchemy import case, func, literal, or_, select
from app.core.constants import NGUONG_BAO_CAO_NHIEU, SO_NGAY_THONG_KE_BAO_CAO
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


def _moc(db: Session):
    # Dùng cùng đồng hồ với cột ngayTao (server_default=now).
    return db.scalar(select(func.now())) - timedelta(days=SO_NGAY_THONG_KE_BAO_CAO)


def vua_dat_nguong(db: Session, id_quan: uuid.UUID) -> bool:
    # Đọc có khóa sau khi đã khóa quán và flush đơn mới, kể cả ở REPEATABLE READ.
    ids = select(BaoCao.idBaoCao).where(
        BaoCao.idDiaDiem == id_quan, BaoCao.ngayTao >= _moc(db)
    ).limit(NGUONG_BAO_CAO_NHIEU + 1).with_for_update()
    return len(db.scalars(ids).all()) == NGUONG_BAO_CAO_NHIEU


def _theo_quan(db: Session, ids=None):
    cho = BaoCao.trangThai == TrangThaiBaoCao.CHO_XU_LY
    gan_day = BaoCao.ngayTao >= _moc(db)
    nguoi_cho = func.count(case((cho, BaoCao.idNguoiDung)).distinct())
    luot = func.count(case((gan_day, 1)))
    stmt = select(
        BaoCao.idDiaDiem,
        func.count().label("tongDon"),
        func.count(BaoCao.idNguoiDung.distinct()).label("tongNguoi"),
        func.count(case((cho, 1))).label("soChoXuLy"),
        func.count(case((BaoCao.trangThai == TrangThaiBaoCao.DA_XU_LY, 1))).label("soDaXuLy"),
        func.count(case((BaoCao.trangThai == TrangThaiBaoCao.BO_QUA, 1))).label("soBoQua"),
        nguoi_cho.label("soNguoiBaoCao"),
        (nguoi_cho >= NGUONG_CAN_XEM_XET).label("canXemXet"),
        luot.label("soLuotGanDay"),
        func.count(case((gan_day, BaoCao.idNguoiDung)).distinct()).label("soNguoiGanDay"),
        literal(SO_NGAY_THONG_KE_BAO_CAO).label("soNgay"),
        (luot >= NGUONG_BAO_CAO_NHIEU).label("baoCaoNhieu"),
        func.max(BaoCao.ngayTao).label("moiNhat"),
    ).group_by(BaoCao.idDiaDiem)
    if ids is not None:
        stmt = stmt.where(BaoCao.idDiaDiem.in_(ids))
    return stmt.subquery()


def dem_theo_quan(db: Session, ids: set[uuid.UUID]):
    if not ids:
        return {}
    return {r["idDiaDiem"]: r for r in db.execute(select(_theo_quan(db, ids))).mappings()}


def _canh_bao(c):
    return or_(c.canXemXet, c.baoCaoNhieu)


def _quan(nhom):
    return select(nhom, DiaDiem.tenDiaDiem, DiaDiem.trangThai).join(
        DiaDiem, DiaDiem.idDiaDiem == nhom.c.idDiaDiem
    )


def theo_quan(db: Session, q: str, page: int, size: int, muc: str, sap_xep: str):
    nhom = _theo_quan(db)
    c = nhom.c
    stmt = _quan(nhom)
    if q:
        stmt = stmt.where(DiaDiem.tenDiaDiem.icontains(q, autoescape=True))
    if muc != "tat_ca":
        stmt = stmt.where({
            "can_xem_xet": _canh_bao(c), "uu_tien": c.canXemXet,
            "nhieu": c.baoCaoNhieu, "binh_thuong": ~_canh_bao(c),
        }[muc])
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    thu_tu = {
        "uu_tien": [c.canXemXet.desc(), c.baoCaoNhieu.desc(), c.soNguoiBaoCao.desc(), c.soLuotGanDay.desc()],
        "tong": [c.tongDon.desc()], "gan_day": [c.soLuotGanDay.desc()], "moi_nhat": [],
    }
    stmt = stmt.order_by(*thu_tu[sap_xep], c.moiNhat.desc(), c.idDiaDiem)
    return db.execute(stmt.offset((page - 1) * size).limit(size)).mappings().all(), total


def chi_tiet_quan(db: Session, id_quan: uuid.UUID):
    row = db.execute(_quan(_theo_quan(db, [id_quan]))).mappings().first()
    if not row:
        return None
    ly_do = select(BaoCao.lyDo, func.count().label("soLan")).where(
        BaoCao.idDiaDiem == id_quan
    ).group_by(BaoCao.lyDo).order_by(func.count().desc(), BaoCao.lyDo).limit(3)
    return {**row, "lyDoPhoBien": db.execute(ly_do).mappings().all()}


def thong_ke(db: Session):
    c = _theo_quan(db).c
    return db.execute(select(
        func.coalesce(func.sum(c.soChoXuLy), 0).label("soChoXuLy"),
        func.coalesce(func.sum(c.soDaXuLy), 0).label("soDaXuLy"),
        func.count(case((_canh_bao(c), 1))).label("soQuanCanXemXet"),
        func.count(case((c.canXemXet, 1))).label("soQuanUuTien"),
        func.count(case((c.baoCaoNhieu, 1))).label("soQuanBaoCaoNhieu"),
    )).mappings().one()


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
        nhom = _theo_quan(db)
        stmt = stmt.outerjoin(nhom, nhom.c.idDiaDiem == BaoCao.idDiaDiem).order_by(
            nhom.c.canXemXet.desc(), nhom.c.baoCaoNhieu.desc(), nhom.c.soNguoiBaoCao.desc()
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
