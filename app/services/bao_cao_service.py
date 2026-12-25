"""Người dùng báo cáo quán (kèm món sai), admin duyệt: món VI_PHAM bị gỡ khỏi quán, có thể ẩn quán."""
import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.constants import NGUONG_CAN_XEM_XET, KetQuaChiTietBaoCao, LoaiThongBao, TrangThaiBaoCao, TrangThaiNoiDung
from app.core.exceptions import AppException, ConflictError, NotFoundError
from app.models.bao_cao import BaoCao
from app.models.dia_diem import DiaDiem
from app.models.nguoi_dung import NguoiDung
from app.repositories import bao_cao_repo, dia_diem_repo, su_kien_admin_repo
from app.schemas.bao_cao import (
    BaoCaoAdminOut,
    BaoCaoOut,
    BoQuaBaoCao,
    ChiTietBaoCaoOut,
    DiaDiemBaoCaoOut,
    GuiBaoCao,
    MonBaoCaoOut,
    NguoiBaoCaoOut,
    XuLyBaoCao,
)
from app.schemas.common import Page
from app.services import thong_bao_service


def _outs(db: Session, ds: list[BaoCao], la_admin: bool) -> list[BaoCaoOut]:
    chi_tiet = bao_cao_repo.chi_tiet_of(db, [bc.idBaoCao for bc in ds])
    counts = bao_cao_repo.dem_theo_quan(db, {bc.idDiaDiem for bc in ds}) if la_admin else {}
    quans = {q.idDiaDiem: q for q in db.scalars(
        select(DiaDiem).where(DiaDiem.idDiaDiem.in_({bc.idDiaDiem for bc in ds}))
    )} if ds else {}
    users = {u.idNguoiDung: u for u in db.scalars(
        select(NguoiDung).where(NguoiDung.idNguoiDung.in_({bc.idNguoiDung for bc in ds}))
    )} if ds and la_admin else {}
    ket_qua = []
    for bc in ds:
        dd = quans[bc.idDiaDiem]
        nguoi = users.get(bc.idNguoiDung)
        stats = counts.get(bc.idDiaDiem)
        count = stats["soNguoiBaoCao"] if stats else 0
        model = BaoCaoAdminOut if la_admin else BaoCaoOut
        ket_qua.append(
            model(
                thongKeQuan=stats,
                soNguoiBaoCao=count,
                canXemXet=count >= NGUONG_CAN_XEM_XET,
                nguongCanhBao=NGUONG_CAN_XEM_XET,
                idBaoCao=bc.idBaoCao,
                diaDiem=DiaDiemBaoCaoOut(idDiaDiem=dd.idDiaDiem, tenDiaDiem=dd.tenDiaDiem, trangThai=dd.trangThai),
                nguoiBaoCao=NguoiBaoCaoOut(idNguoiDung=nguoi.idNguoiDung, hoTen=nguoi.hoTen, email=nguoi.email)
                if nguoi
                else None,
                lyDo=bc.lyDo,
                moTa=bc.moTa,
                trangThai=bc.trangThai,
                ketQuaXuLy=bc.ketQuaXuLy,
                xuLyLuc=bc.xuLyLuc,
                ngayTao=bc.ngayTao,
                chiTiet=[
                    ChiTietBaoCaoOut(
                        idChiTietBaoCao=ct.idChiTietBaoCao,
                        monAn=MonBaoCaoOut(idMonAn=mon.idMonAn, tenMon=mon.tenMon),
                        ketQuaXuLy=ct.ketQuaXuLy or KetQuaChiTietBaoCao.CHO_XU_LY,
                    )
                    for ct, mon in chi_tiet.get(bc.idBaoCao, [])
                ],
            )
        )
    return ket_qua


def gui(db: Session, user: NguoiDung, body: GuiBaoCao) -> BaoCaoOut:
    # Khóa theo quán để hai lượt gửi đồng thời không cùng phát cảnh báo vượt ngưỡng.
    dd = db.get(DiaDiem, body.idDiaDiem, with_for_update=True, populate_existing=True)
    if not dd or dd.trangThai != TrangThaiNoiDung.ACTIVE:
        raise NotFoundError("Không tìm thấy địa điểm", "DIA_DIEM_NOT_FOUND")
    dang_cho = bao_cao_repo.nguoi_dang_cho(db, dd.idDiaDiem)
    if user.idNguoiDung in dang_cho:
        raise ConflictError("Bạn đã có báo cáo về địa điểm này đang chờ xử lý", "BAO_CAO_DANG_CHO")
    for id_mon in body.idMonAn:
        if dia_diem_repo.get_link(db, id_mon, dd.idDiaDiem) is None:
            raise AppException("MON_KHONG_THUOC_QUAN", "Món được báo cáo không có trong thực đơn của quán", 400)
    bc = bao_cao_repo.create(
        db,
        idNguoiDung=user.idNguoiDung,
        idDiaDiem=dd.idDiaDiem,
        lyDo=body.lyDo.strip(),
        moTa=body.moTa,
        trangThai=TrangThaiBaoCao.CHO_XU_LY.value,
    )
    bao_cao_repo.add_chi_tiet(db, bc.idBaoCao, body.idMonAn)
    if len(dang_cho) + 1 == NGUONG_CAN_XEM_XET:
        loai = "bao_cao_dat_nguong"
    elif bao_cao_repo.vua_dat_nguong(db, dd.idDiaDiem):
        loai = "bao_cao_nhieu"
    else:
        loai = "bao_cao_moi"
    su_kien_admin_repo.ghi(db, loai, bc.idBaoCao)
    db.commit()
    db.refresh(bc)
    return _outs(db, [bc], la_admin=False)[0]


def list_cua_toi(db: Session, user: NguoiDung, page: int, size: int) -> Page[BaoCaoOut]:
    items, total = bao_cao_repo.search(db, id_nguoi_dung=user.idNguoiDung, page=page, size=size)
    return Page[BaoCaoOut](items=_outs(db, items, la_admin=False), total=total, page=page, size=size)


def list_admin(
    db: Session, trang_thai: str | None, page: int, size: int, id_dia_diem: uuid.UUID | None = None,
    q: str = "", uu_tien: bool = True,
) -> Page[BaoCaoAdminOut]:
    items, total = bao_cao_repo.search(
        db, trang_thai=trang_thai, page=page, size=size, id_dia_diem=id_dia_diem, q=q.strip(), uu_tien=uu_tien
    )
    return Page[BaoCaoAdminOut](items=_outs(db, items, la_admin=True), total=total, page=page, size=size)


def _get(db: Session, id_bao_cao: uuid.UUID, *, khoa: bool = False) -> BaoCao:
    bc = bao_cao_repo.get_by_id(db, id_bao_cao, khoa=khoa)
    if not bc:
        raise NotFoundError("Không tìm thấy báo cáo", "BAO_CAO_NOT_FOUND")
    return bc


def get_admin(db: Session, id_bao_cao: uuid.UUID) -> BaoCaoOut:
    return _outs(db, [_get(db, id_bao_cao)], la_admin=True)[0]


def _khoa_dang_cho(db: Session, id_bao_cao: uuid.UUID) -> BaoCao:
    # Luôn khóa quán trước báo cáo, cùng thứ tự với gui().
    bc = _get(db, id_bao_cao)
    db.get(DiaDiem, bc.idDiaDiem, with_for_update=True, populate_existing=True)
    bc = _get(db, id_bao_cao, khoa=True)
    if bc.trangThai != TrangThaiBaoCao.CHO_XU_LY:
        raise ConflictError("Báo cáo đã được xử lý hoặc bỏ qua", "BAO_CAO_DA_XU_LY")
    return bc


def bo_qua(db: Session, id_bao_cao: uuid.UUID, body: BoQuaBaoCao) -> BaoCaoOut:
    bc = _khoa_dang_cho(db, id_bao_cao)
    for ct, _ in bao_cao_repo.chi_tiet_of(db, [id_bao_cao]).get(id_bao_cao, []):
        ct.ketQuaXuLy = KetQuaChiTietBaoCao.BO_QUA.value
    bc.trangThai = TrangThaiBaoCao.BO_QUA.value
    bc.ketQuaXuLy = body.ketQuaXuLy
    bc.xuLyLuc = datetime.now()
    su_kien_admin_repo.ghi(db, "bao_cao_bo_qua", id_bao_cao)
    db.commit()
    db.refresh(bc)
    return _outs(db, [bc], la_admin=True)[0]


def xu_ly(db: Session, id_bao_cao: uuid.UUID, body: XuLyBaoCao) -> BaoCaoOut:
    bc = _khoa_dang_cho(db, id_bao_cao)
    chi_tiet = {ct.idChiTietBaoCao: ct for ct, _ in bao_cao_repo.chi_tiet_of(db, [bc.idBaoCao]).get(bc.idBaoCao, [])}
    ket_qua = {k.idChiTietBaoCao: k.ketQua for k in body.chiTiet}
    if set(ket_qua) != set(chi_tiet):
        raise AppException("KET_QUA_KHONG_KHOP", "Cần gửi kết quả cho đúng và đủ các món trong báo cáo", 400)

    for id_ct, kq in ket_qua.items():
        ct = chi_tiet[id_ct]
        ct.ketQuaXuLy = kq.value
        if kq == KetQuaChiTietBaoCao.VI_PHAM:
            # gỡ món khỏi quán; bao_cao_repo.mon_bi_go chặn pipeline gắn lại
            dia_diem_repo.unlink_mon(db, ct.idMonAn, bc.idDiaDiem)
    if body.anQuan:
        dia_diem_repo.get_by_id(db, bc.idDiaDiem).trangThai = TrangThaiNoiDung.HIDDEN.value
    bc.trangThai = TrangThaiBaoCao.DA_XU_LY.value
    bc.ketQuaXuLy = body.ketQuaXuLy
    bc.xuLyLuc = datetime.now()
    _bao_ket_qua(db, bc, so_vi_pham=sum(kq == KetQuaChiTietBaoCao.VI_PHAM for kq in ket_qua.values()), an_quan=body.anQuan)
    su_kien_admin_repo.ghi(db, "bao_cao_da_xu_ly", bc.idBaoCao)
    db.commit()
    db.refresh(bc)
    return _outs(db, [bc], la_admin=True)[0]


def _bao_ket_qua(db: Session, bc: BaoCao, *, so_vi_pham: int, an_quan: bool) -> None:
    ten_quan = dia_diem_repo.get_by_id(db, bc.idDiaDiem).tenDiaDiem
    if an_quan:
        ket_qua = "Quán đã được ẩn khỏi HueTaste."
    elif so_vi_pham:
        ket_qua = f"Đã gỡ {so_vi_pham} món sai khỏi thực đơn của quán."
    else:
        ket_qua = "Không phát hiện thông tin sai."
    noi_dung = f"{ten_quan}: {ket_qua}"
    if bc.ketQuaXuLy:
        noi_dung += f" Ghi chú: {bc.ketQuaXuLy}"
    thong_bao_service.tao(
        db,
        bc.idNguoiDung,
        LoaiThongBao.BAO_CAO,
        f"bao_cao:{bc.idBaoCao}",
        "Báo cáo của bạn đã được xử lý",
        noi_dung,
        idBaoCao=bc.idBaoCao,
        idDiaDiem=bc.idDiaDiem,
    )
