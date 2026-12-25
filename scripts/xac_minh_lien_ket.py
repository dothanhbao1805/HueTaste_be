"""Rà soát liên kết hiện có. Mặc định chạy thử, thêm --ap-dung để lưu bằng chứng."""
import argparse

from app.core.config import settings
from app.db.session import SessionLocal
from app.repositories import mon_an_repo
from app.schemas.du_lieu_am_thuc import XacMinhMonOut
from app.services import thu_thap_service as tt


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ap-dung", action="store_true")
    parser.add_argument("--mon", help="Chỉ rà soát đúng tên món này")
    parser.add_argument("--duyet", help="Chỉ duyệt món có tên này khi có ảnh và bằng chứng")
    args = parser.parse_args()
    with SessionLocal() as db, tt.khoa_thu_thap(db) as locked:
        if not locked:
            raise RuntimeError("Đang thu thập dữ liệu")
        ds = mon_an_repo.list_chua_an(db)
        for mon in sorted(ds, key=lambda m: m.tenMon != args.duyet):
            if args.mon and mon.tenMon != args.mon:
                continue
            kq = XacMinhMonOut(tenMon=mon.tenMon, trangThai=mon.trangThai)
            tk = tt._thong_ke_quan()
            kq.coQuan = tt._tim_quan_cho_mon(
                db, mon, 0, settings.HUE_BAN_KINH_KM, tk, ket_qua=kq, chi_lien_ket_cu=True
            )
            if args.duyet == mon.tenMon and kq.coQuan and tt._anh_tai_duoc(mon.hinhAnh):
                tt._duyet_mon(db, mon, kq)
            print(mon.tenMon, mon.trangThai, len(kq.bangChungQuan), "/", kq.soQuanLienQuan,
                  kq.loi, "loi", tk["loi"], flush=True)
            if mon.tenMon == args.duyet:
                for bc in kq.bangChungQuan:
                    print(bc.tenDiaDiem, bc.url, bc.trichDan[:160], flush=True)
            if args.ap_dung:
                db.commit()
            else:
                db.rollback()


if __name__ == "__main__":
    main()
