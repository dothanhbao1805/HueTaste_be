"""Bổ sung dữ liệu dinh dưỡng theo lô cho món đã có trong danh mục."""

import logging
import time
import uuid
from collections.abc import Callable, Collection
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ExternalServiceError
from app.core.han_thu_thap import HetGioThuThap, kiem_tra
from app.db.session import SessionLocal
from app.repositories import mon_an_repo
from app.services import nguon_dinh_duong_service, serper_service, thu_thap_service

logger = logging.getLogger(__name__)
_KHOA = "huetaste_dinh_duong"
_CHO_TRA_LAI = timedelta(days=7)
_MUC_BANG_MON_AN = "dulieuphapluat.vn/cong-cu/gia-tri-dinh-duong-mon-an/"


def tra_cuu(ten_mon: str) -> tuple[str, dict[str, Decimal]] | None:
    kiem_tra()
    links = serper_service.tim_web(f'"{ten_mon}" dinh dưỡng calo khẩu phần 100 g')
    if ket_qua := _doc_nguon(links, ten_mon):
        return ket_qua
    # Tìm tiếp trong danh mục có bảng số liệu thành phẩm khi tìm web chung không có nguồn phù hợp.
    kiem_tra()
    links_bang = serper_service.tim_web(f'site:{_MUC_BANG_MON_AN} "{ten_mon}"')
    links_moi = [link for link in links_bang if link.startswith(f"https://{_MUC_BANG_MON_AN}") and link not in links]
    return _doc_nguon(links_moi, ten_mon)


def _doc_nguon(links: list[str], ten_mon: str) -> tuple[str, dict[str, Decimal]] | None:
    for link in links:
        kiem_tra()
        trang = nguon_dinh_duong_service.tai_trang(link)
        kiem_tra()
        if trang is None:
            continue
        url, html = trang
        if chi_so := nguon_dinh_duong_service.trich_xuat(html, ten_mon):
            return url, chi_so
    return None


def chay(
    session_factory: Callable[[], Session] = SessionLocal,
    *,
    so_mon: int | None = None,
    ids_mon: Collection[uuid.UUID] | None = None,
    han_chot: float | None = None,
    bao_tien_do: Callable[[dict[str, int]], None] | None = None,
) -> dict[str, int]:
    """Xử lý một lô. Chỉ định ID để tra lại ngay các món thiếu dữ liệu."""
    if not settings.SERPER_API_KEY:
        raise ExternalServiceError("Chưa cấu hình SERPER_API_KEY", "SERPER_NOT_CONFIGURED")
    size = so_mon if so_mon is not None else settings.DINH_DUONG_SO_MON
    if size < 1:
        raise ValueError("Số món phải lớn hơn 0")
    thong_ke = {"daLuu": 0, "chuaCoNguon": 0, "loiSerper": 0, "dangChay": 0}
    if han_chot is not None and ids_mon is not None:
        thong_ke["chuaTra"] = len(ids_mon)
    with session_factory() as db_khoa, thu_thap_service.khoa_thu_thap(db_khoa, _KHOA) as co_khoa:
        if not co_khoa:
            thong_ke["dangChay"] = 1
            return thong_ke
        # TIMESTAMP của repo được đọc/ghi theo UTC, không giữ giao dịch lúc gọi mạng.
        truoc = datetime.now(timezone.utc).replace(tzinfo=None) - _CHO_TRA_LAI
        with session_factory() as db:
            lo = mon_an_repo.list_cho_tra_dinh_duong(db, truoc, size, ids_mon=ids_mon)
        if han_chot is not None:
            thong_ke["chuaTra"] = len(lo)
        if bao_tien_do:
            bao_tien_do(thong_ke)
        for id_mon, ten in lo:
            try:
                if han_chot is not None and time.monotonic() >= han_chot:
                    raise HetGioThuThap
                ket_qua = tra_cuu(ten)
                if han_chot is not None and time.monotonic() >= han_chot:
                    raise HetGioThuThap
            except HetGioThuThap:
                thong_ke["hetGio"] = 1
                break
            except ExternalServiceError as e:
                logger.warning("Tạm dừng lô dinh dưỡng: %s", e.code)
                thong_ke["loiSerper"] = 1
                break
            with session_factory() as db, db.begin():
                mon = mon_an_repo.get_de_luu_dinh_duong(db, id_mon)
                if mon is None or mon.tenMon != ten:
                    continue
                mon.lanTraDinhDuong = datetime.now(timezone.utc).replace(tzinfo=None)
                if ket_qua is None:
                    thong_ke["chuaCoNguon"] += 1
                else:
                    mon.nguonDinhDuong, chi_so = ket_qua
                    mon.nangLuongKcal = chi_so.get("nangLuongKcal")
                    mon.damG = chi_so.get("damG")
                    mon.carbohydrateG = chi_so.get("carbohydrateG")
                    mon.chatBeoG = chi_so.get("chatBeoG")
                    thong_ke["daLuu"] += 1
            if "chuaTra" in thong_ke:
                thong_ke["chuaTra"] -= 1
            if bao_tien_do:
                bao_tien_do(thong_ke)
    logger.info("Bổ sung dinh dưỡng: %s", thong_ke)
    return thong_ke
