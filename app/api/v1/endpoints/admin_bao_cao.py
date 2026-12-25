import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import sessionmaker

from app.api.deps import DbSession, bearer, require_admin
from app.core.constants import TrangThaiBaoCao
from app.core.exceptions import NotFoundError
from app.repositories import bao_cao_repo
from app.schemas.bao_cao import (
    BaoCaoAdminOut, BoQuaBaoCao, ChiTietThongKeQuan, QuanCanXemXetOut, SoBaoCaoChoXuLyOut, ThongKeBaoCaoOut, XuLyBaoCao,
)
from app.schemas.common import Page
from app.services import bao_cao_service, su_kien_admin_service

router = APIRouter(prefix="/admin/bao-cao", tags=["Admin - Báo cáo"], dependencies=[Depends(require_admin)])


@router.get("", response_model=Page[BaoCaoAdminOut])
def list_bao_cao(
    db: DbSession,
    trangThai: TrangThaiBaoCao | None = None,
    idDiaDiem: uuid.UUID | None = None,
    uuTienCanXemXet: bool = True,
    q: Annotated[str, Query(max_length=255)] = "",
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    return bao_cao_service.list_admin(
        db, trangThai.value if trangThai else None, page, size, idDiaDiem, q, uuTienCanXemXet
    )


@router.get("/can-xem-xet", response_model=Page[QuanCanXemXetOut])
def can_xem_xet(
    db: DbSession,
    q: Annotated[str, Query(max_length=255)] = "",
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    items, total = bao_cao_repo.theo_quan(db, q.strip(), page, size, "can_xem_xet", "uu_tien")
    return Page[QuanCanXemXetOut](items=items, total=total, page=page, size=size)


@router.get("/theo-quan", response_model=Page[QuanCanXemXetOut])
def theo_quan(
    db: DbSession,
    muc: Literal["tat_ca", "uu_tien", "nhieu", "binh_thuong"] = "tat_ca",
    sapXep: Literal["uu_tien", "tong", "gan_day", "moi_nhat"] = "uu_tien",
    q: Annotated[str, Query(max_length=255)] = "",
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    items, total = bao_cao_repo.theo_quan(db, q.strip(), page, size, muc, sapXep)
    return Page[QuanCanXemXetOut](items=items, total=total, page=page, size=size)


@router.get("/quan/{idDiaDiem}/thong-ke", response_model=ChiTietThongKeQuan)
def thong_ke_quan(idDiaDiem: uuid.UUID, db: DbSession):
    result = bao_cao_repo.chi_tiet_quan(db, idDiaDiem)
    if result is None:
        raise NotFoundError("Không tìm thấy lịch sử báo cáo", "BAO_CAO_NOT_FOUND")
    return result


@router.get("/thong-ke", response_model=ThongKeBaoCaoOut)
def thong_ke(db: DbSession):
    return bao_cao_repo.thong_ke(db)


@router.get("/cho-xu-ly", response_model=SoBaoCaoChoXuLyOut)
def so_bao_cao_cho_xu_ly(db: DbSession):
    return SoBaoCaoChoXuLyOut(soChoXuLy=bao_cao_repo.dem_cho_xu_ly(db))


@router.get("/su-kien", response_class=StreamingResponse)
def stream_bao_cao(
    db: DbSession,
    creds: Annotated[HTTPAuthorizationCredentials, Depends(bearer)],
    sau: Annotated[int | None, Query(ge=0, le=2**63 - 1)] = None,
):
    tao_phien = sessionmaker(bind=db.get_bind(), expire_on_commit=False)
    return StreamingResponse(
        su_kien_admin_service.stream(tao_phien, creds, sau),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"},
    )


@router.get("/{id_bao_cao}", response_model=BaoCaoAdminOut)
def get_bao_cao(id_bao_cao: uuid.UUID, db: DbSession):
    return bao_cao_service.get_admin(db, id_bao_cao)


@router.post("/{id_bao_cao}/bo-qua", response_model=BaoCaoAdminOut)
def bo_qua_bao_cao(id_bao_cao: uuid.UUID, body: BoQuaBaoCao, db: DbSession):
    return bao_cao_service.bo_qua(db, id_bao_cao, body)


@router.post("/{id_bao_cao}/xu-ly", response_model=BaoCaoAdminOut)
def xu_ly_bao_cao(id_bao_cao: uuid.UUID, body: XuLyBaoCao, db: DbSession):
    return bao_cao_service.xu_ly(db, id_bao_cao, body)
