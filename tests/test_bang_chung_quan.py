from datetime import datetime, timedelta

import pytest

from app.core.exceptions import ExternalServiceError
from app.models import MonAnDiaDiem
from app.schemas.du_lieu_am_thuc import NguonWeb
from app.services import bang_chung_quan as bc

QUAN = {"ten": "Nhà hàng chay Sân Mây", "id": "q1", "diaChi": "8 Thanh Tịnh, Huế"}
NGUON = NguonWeb(tieuDe="Sân Mây Huế", trichDan="Thực đơn gồm cơm chay theo phần.", url="https://menu.vn/hue")


def test_chon_dung_nguon_va_tai_su_dung(monkeypatch):
    monkeypatch.setattr(bc.serper_service, "tim_web", lambda q: pytest.fail("Đã có nguồn"))
    monkeypatch.setattr(bc.llm_service, "generate_json", lambda *a, **kw: [0])
    result = bc.tim("Cơm chay Huế", [QUAN], [NGUON], [])
    assert result["q1"].trichDan == NGUON.trichDan and result["q1"].url == NGUON.url


@pytest.mark.parametrize("ids", [[], [-1], [True], [2], "0", None])
def test_tu_choi_suy_doan_va_chi_so_sai(monkeypatch, ids):
    monkeypatch.setattr(bc.llm_service, "generate_json", lambda *a, **kw: ids)
    assert not bc.tim("Cơm chay Huế", [QUAN], [NGUON], [])


def test_ten_quan_khong_phai_bang_chung(monkeypatch):
    p = dict(QUAN, ten="Quán Cơm Chay Huế")
    monkeypatch.setattr(bc.serper_service, "tim_web", lambda q: [
        dict(title=p["ten"], snippet="Không gian thoáng mát", link="https://menu.vn/hue"),
        dict(title=p["ten"], snippet="Cơm chay Huế", link="javascript:alert(1)"),
    ])
    monkeypatch.setattr(bc.llm_service, "generate_json", lambda *a, **kw: pytest.fail("Không có nguồn"))
    assert bc.tim("Cơm chay Huế", [p], [], []) == {}


def test_loi_tim_kiem_khong_tao_bang_chung(monkeypatch):
    def loi(q):
        raise ExternalServiceError("Lỗi")

    monkeypatch.setattr(bc.serper_service, "tim_web", loi)
    errors = []
    assert not bc.tim("Cơm chay Huế", [QUAN], [], errors)
    assert errors == ["Tìm thực đơn"]


def test_han_bang_chung():
    link = MonAnDiaDiem(daXacMinh=True, ngayXacMinh=datetime.now(), nguonXacMinh=NGUON.url,
                        noiDungXacMinh=NGUON.trichDan)
    assert bc.con_han(link, QUAN["ten"])
    link.ngayXacMinh -= timedelta(days=91)
    assert not bc.con_han(link, QUAN["ten"])
