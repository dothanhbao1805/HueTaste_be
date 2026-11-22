from fastapi import APIRouter, BackgroundTasks, Depends, status

from app.api.deps import DbSession, require_admin
from app.core.exceptions import ConflictError
from app.schemas.common import Message
from app.schemas.thu_thap import TrangThaiThuThapOut, YeuCauThuThap
from app.services import thu_thap_service

router = APIRouter(prefix="/admin/thu-thap", tags=["Admin - Thu thập dữ liệu"], dependencies=[Depends(require_admin)])


@router.post("", response_model=Message, status_code=status.HTTP_202_ACCEPTED)
def bat_dau_thu_thap(body: YeuCauThuThap, background_tasks: BackgroundTasks, db: DbSession):
    # báo 409 thay vì để chay() bỏ qua im lặng khi khoá đang bị giữ
    if thu_thap_service.dang_chay(db):
        raise ConflictError("Đang có tiến trình thu thập chạy, thử lại sau khi xong", "THU_THAP_DANG_CHAY")
    # Chạy sau khi trả response; thu_thap_service.chay tự mở session riêng và giữ khoá GET_LOCK
    background_tasks.add_task(thu_thap_service.chay, body.loai, body.soMon)
    return Message(message="Đã bắt đầu thu thập dữ liệu, xem tiến độ ở GET /admin/thu-thap/trang-thai")


@router.get("/trang-thai", response_model=TrangThaiThuThapOut)
def trang_thai_thu_thap(db: DbSession):
    return thu_thap_service.trang_thai(db)
