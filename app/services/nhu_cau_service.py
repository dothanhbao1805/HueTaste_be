"""Nhu cầu ăn uống theo ngày: người dùng đặt trước giờ ăn, ngân sách, ghi chú, nguyên liệu cần tránh
cho từng bữa; /goi-y dùng lại."""
import uuid
from datetime import date, datetime

from sqlalchemy.orm import Session

from app.core.constants import CHE_DO_CHAY
from app.core.exceptions import AppException, NotFoundError
from app.models.nguoi_dung import NguoiDung
from app.models.nhu_cau_theo_ngay import NhuCauTheoNgay
from app.repositories import che_do_an_repo, nguyen_lieu_repo, nhu_cau_repo
from app.schemas.mon_an import NguyenLieuItemOut
from app.schemas.nhu_cau import AnChayHomNay, CapNhatNhuCau, ChonAnChay, NhuCauOut
from app.services.ngu_canh_service import TZ_VN


def _hom_nay() -> date:
    return datetime.now(TZ_VN).date()


def che_do_hom_nay(db: Session, user: NguoiDung, body: ChonAnChay | None = None) -> AnChayHomNay:
    ngay = _hom_nay()
    if body is not None:
        if body.ngay != ngay:
            raise AppException("NGAY_DA_DOI", "Đã sang ngày mới, vui lòng tải lại nhu cầu")
        nhu_cau_repo.dat_an_chay(db, user.idNguoiDung, ngay, body.anChay)
        db.commit()
    diets = che_do_an_repo.list_of_user(db, user.idNguoiDung)
    return AnChayHomNay(
        ngay=ngay,
        anChay=nhu_cau_repo.an_chay(db, user.idNguoiDung, ngay),
        theoHoSo=any(cd.tenCheDo.casefold() == CHE_DO_CHAY.casefold() for _, cd in diets),
    )


def _to_out(db: Session, ds: list[NhuCauTheoNgay]) -> list[NhuCauOut]:
    if not ds:
        return []
    chay = nhu_cau_repo.an_chay(db, ds[0].idNguoiDung, ds[0].ngay)
    ids_theo_nc = {nc.idNhuCauTheoNgay: nhu_cau_repo.tach_ids(nc.nguyenLieuTranh) for nc in ds}
    nl = {
        x.idNguyenLieu: NguyenLieuItemOut.model_validate(x)
        for x in nguyen_lieu_repo.get_many(db, list({i for ids in ids_theo_nc.values() for i in ids}))
    }
    return [
        NhuCauOut(
            idNhuCauTheoNgay=nc.idNhuCauTheoNgay,
            ngay=nc.ngay,
            anChay=chay,
            buaAn=nc.buaAn,
            gioAn=nc.gioAn,
            nganSach=nc.nganSach,
            ghiChu=nc.ghiChu,
            nguyenLieuTranh=[nl[i] for i in ids_theo_nc[nc.idNhuCauTheoNgay] if i in nl],
            ngayCapNhat=nc.ngayCapNhat,
        )
        for nc in ds
    ]


def list_cua_toi(db: Session, user: NguoiDung, ngay: date | None) -> list[NhuCauOut]:
    return _to_out(db, nhu_cau_repo.list_theo_ngay(db, user.idNguoiDung, ngay or _hom_nay()))


def cap_nhat(db: Session, user: NguoiDung, body: CapNhatNhuCau) -> NhuCauOut:
    if len(nguyen_lieu_repo.get_many(db, body.nguyenLieuTranh)) != len(body.nguyenLieuTranh):
        raise AppException("NGUYEN_LIEU_NOT_FOUND", "Có nguyên liệu cần tránh không tồn tại")
    nc = nhu_cau_repo.upsert(
        db,
        user.idNguoiDung,
        body.ngay or _hom_nay(),
        body.buaAn,
        gioAn=body.gioAn,
        nganSach=body.nganSach,
        ghiChu=body.ghiChu,
        nguyenLieuTranh=nhu_cau_repo.ghep_ids(body.nguyenLieuTranh),
    )
    if body.anChay is not None:
        nhu_cau_repo.dat_an_chay(db, user.idNguoiDung, nc.ngay, body.anChay)
    db.commit()
    db.refresh(nc)
    return _to_out(db, [nc])[0]


def xoa(db: Session, user: NguoiDung, id_nhu_cau: uuid.UUID) -> None:
    nc = nhu_cau_repo.get_by_id(db, id_nhu_cau)
    if not nc or nc.idNguoiDung != user.idNguoiDung:
        raise NotFoundError("Không tìm thấy nhu cầu", "NHU_CAU_NOT_FOUND")
    nhu_cau_repo.delete(db, nc)  # NguCanh.idNhuCauTheoNgay tự về NULL (FK SET NULL)
    db.commit()
