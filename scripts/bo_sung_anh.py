"""python -m scripts.bo_sung_anh [--ap-dung]. Chỉ bổ sung bìa trống."""
import argparse

from sqlalchemy import func, select

from app.core.exceptions import ExternalServiceError
from app.db.session import SessionLocal
from app.models import DiaDiem, MonAn
from app.repositories import anh_repo
from app.services import serper_service, thu_thap_service as tt, wikipedia_service


def tim_anh(db, dt):
    for anh in tt._anh_cua(db, dt):
        if tt._anh_tai_duoc(anh.url):
            return {"url": anh.url, "nguon": "Gallery"}
    mon = isinstance(dt, MonAn)
    ten = dt.tenMon if mon else dt.tenDiaDiem
    try:
        if mon and dt.maWikipedia:
            nd = wikipedia_service.lay_noi_dung(dt.maWikipedia)
            if nd and tt._anh_tai_duoc(nd.get("anh")):
                return {"url": nd["anh"], "nguon": "Wikipedia"}
        if not mon and dt.maGooglePlace and dt.viDo is not None and dt.kinhDo is not None:
            places = serper_service.tim_quan(f"{ten} {dt.diaChi or 'Huế'}", float(dt.viDo), float(dt.kinhDo))
            for p in places:
                if p["id"] == dt.maGooglePlace and tt._anh_tai_duoc(p["anh"]):
                    return {"url": p["anh"], "nguon": "Google Maps"}
    except ExternalServiceError:
        pass  # thử nguồn dự phòng
    q = f"{tt._tu_khoa_mon(dt)} món ăn" if mon else f"{ten} {dt.diaChi or 'Huế'}"
    ket_qua = []

    def chon(anh):
        ket_qua.append(anh)
        return True

    tt._them_anh(serper_service.tim_anh(q, 18), ten, 1, chon, anh_mon=mon)
    return next(iter(ket_qua), None)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ap-dung", action="store_true")
    args = parser.parse_args()
    with SessionLocal() as db:
        for model in (MonAn, DiaDiem):
            stmt = select(model).where(func.coalesce(func.trim(model.hinhAnh), "") == "")
            for dt in db.scalars(stmt).all():
                mon = isinstance(dt, MonAn)
                ten = dt.tenMon if mon else dt.tenDiaDiem
                if ten.startswith(("[TEST-BC]", "QA realtime ")):
                    print("Bỏ qua dữ liệu thử nghiệm", ten)
                    continue
                try:
                    anh = tim_anh(db, dt)
                except ExternalServiceError as exc:
                    print(ten, exc.message)
                    continue
                print(ten, (anh or {}).get("nguon"), (anh or {}).get("tieuDe", ""))
                if args.ap_dung and anh:
                    db.refresh(dt, with_for_update=True)
                    if not (dt.hinhAnh or "").strip():
                        dt.hinhAnh = anh["url"]
                        if mon:
                            anh_repo.them_mon(db, dt.idMonAn, anh)
                        else:
                            anh_repo.them_dia_diem(db, dt.idDiaDiem, anh)
                    db.commit()


if __name__ == "__main__":
    main()
