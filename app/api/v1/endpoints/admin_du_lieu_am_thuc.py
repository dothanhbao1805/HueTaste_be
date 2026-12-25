from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from sqlalchemy.orm import sessionmaker

from app.api.deps import DbSession, require_admin
from app.core.constants import TrangThaiNoiDung
from app.schemas.common import Page
from app.schemas.du_lieu_am_thuc import DiaDiemAdminOut, MonAnAdminOut, XacMinhMonOut
from app.services import du_lieu_am_thuc_service, thu_thap_service

router = APIRouter(prefix="/admin", tags=["Admin - Dữ liệu ẩm thực"], dependencies=[Depends(require_admin)])


@router.get("/mon-an", response_model=Page[MonAnAdminOut])
def list_mon_an(
    db: DbSession,
    q: Annotated[str | None, Query(description="Tên món ăn")] = None,
    trangThai: TrangThaiNoiDung | None = None,
    idDanhMucMonAn: UUID | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Page[MonAnAdminOut]:
    return du_lieu_am_thuc_service.list_mon_an(
        db, q=q, trang_thai=trangThai, id_danh_muc=idDanhMucMonAn, page=page, size=size
    )


@router.post("/mon-an/{id_mon}/xac-minh", response_model=XacMinhMonOut)
def xac_minh_mon_an(id_mon: UUID, db: DbSession, background_tasks: BackgroundTasks) -> XacMinhMonOut:
    kq = thu_thap_service.xac_minh_admin(db, id_mon)
    if kq.trangThai == TrangThaiNoiDung.ACTIVE:
        background_tasks.add_task(thu_thap_service.dich_ngay, (id_mon,), sessionmaker(bind=db.get_bind()))
    return kq


@router.get("/dia-diem", response_model=Page[DiaDiemAdminOut])
def list_dia_diem(
    db: DbSession,
    q: Annotated[str | None, Query(description="Tên địa điểm hoặc địa chỉ")] = None,
    trangThai: TrangThaiNoiDung | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Page[DiaDiemAdminOut]:
    return du_lieu_am_thuc_service.list_dia_diem(db, q=q, trang_thai=trangThai, page=page, size=size)
