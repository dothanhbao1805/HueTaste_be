import os
import time
from pathlib import Path

from app.core.constants import LoaiThuThap
from app.core.han_thu_thap import han_tac_vu
from app.services import dinh_duong_service, thu_thap_service, worker_service


def test_worker_truyen_han_chot_vao_tac_vu(monkeypatch):
    da_goi = []
    monkeypatch.setattr(thu_thap_service, "chay", lambda loai, *, han_chot_tuyet_doi: da_goi.append(
        (loai, han_chot_tuyet_doi)
    ))
    monkeypatch.setattr(dinh_duong_service, "chay", lambda *, han_chot: da_goi.append(
        (han_tac_vu.get(), han_chot)
    ))
    han_chot = time.monotonic() + 600
    worker_service._chay_tac_vu(LoaiThuThap.MON_AN, han_chot)
    worker_service._chay_tac_vu(LoaiThuThap.DIA_DIEM, han_chot)
    worker_service._chay_tac_vu(None, han_chot)
    assert da_goi == [(LoaiThuThap.MON_AN, han_chot), (LoaiThuThap.DIA_DIEM, han_chot), (han_chot, han_chot)]
    assert han_tac_vu.get() is None


def _tac_vu_treo(loai, han_chot):
    Path(os.environ["HUETASTE_TEST_WORKER_MARKER"]).touch()
    time.sleep(30)


def test_worker_ngat_tien_trinh_treo_khi_het_gio(monkeypatch, tmp_path, caplog):
    assert worker_service._TOI_DA_GIAY == 600
    cho = 15  # tính cả khởi động tiến trình spawn trên Windows
    danh_dau = tmp_path / "started"
    monkeypatch.setenv("HUETASTE_TEST_WORKER_MARKER", str(danh_dau))
    monkeypatch.setattr(worker_service, "_TOI_DA_GIAY", cho)
    monkeypatch.setattr(worker_service, "_chay_tac_vu", _tac_vu_treo)

    bat_dau = time.monotonic()
    worker_service.bo_sung_dinh_duong()
    assert time.monotonic() - bat_dau <= cho + 0.5
    assert danh_dau.is_file()
    assert "dừng lượt này" in caplog.text
