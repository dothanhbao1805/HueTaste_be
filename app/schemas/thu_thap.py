from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.core.constants import LoaiThuThap


class YeuCauThuThap(BaseModel):
    loai: LoaiThuThap = LoaiThuThap.TAT_CA
    soMon: int | None = Field(default=None, ge=1, le=300)


class LanThuThapOut(BaseModel):
    loai: LoaiThuThap
    soMon: int | None = None  # số món yêu cầu (đã áp mặc định); None khi chỉ thu thập địa điểm
    batDau: datetime
    ketThuc: datetime | None = None  # None khi đang chạy
    ketQua: dict[str, Any] | None = None  # {monAn: {...}, diaDiem: {...}, loi?: str} như thu_thap_service.chay


class TrangThaiThuThapOut(BaseModel):
    dangChay: bool  # MySQL: theo khoá GET_LOCK nên thấy cả worker/CLI ở tiến trình khác
    lanCuoi: LanThuThapOut | None = None  # lần chạy gần nhất trong tiến trình API này
