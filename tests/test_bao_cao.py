import asyncio
import uuid
from datetime import datetime

from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core import security
from app.models import DiaDiem, MonAnDiaDiem
from app.models.bao_cao import BaoCao
from app.repositories import bao_cao_repo, su_kien_admin_repo
from app.services import serper_service, su_kien_admin_service, thu_thap_service
from tests.conftest import auth_header
from tests.du_lieu_mau import tao_du_lieu
from tests.test_admin import _admin_token

URL = "/api/v1/bao-cao"
URL_ADMIN = "/api/v1/admin/bao-cao"


def _gui(client, h, d, mon=("banh_beo",), **kw):
    body = {"idDiaDiem": str(d["gan"].idDiaDiem), "lyDo": "Sai thực đơn", "idMonAn": [str(d[m].idMonAn) for m in mon]}
    return client.post(URL, json={**body, **kw}, headers=h)


def _id_link(db_session, mon, quan):
    return db_session.scalar(
        select(MonAnDiaDiem.idMonAnDiaDiem).where(
            MonAnDiaDiem.idMonAn == mon.idMonAn, MonAnDiaDiem.idDiaDiem == quan.idDiaDiem
        )
    )


def test_user_gui_va_xem_bao_cao(client, db_session, user_token):
    d = tao_du_lieu(db_session)
    h = auth_header(user_token)
    r = _gui(client, h, d, mon=("banh_beo", "banh_beo"), moTa="Quán không bán bánh bèo")
    assert r.status_code == 201, r.text
    bc = r.json()
    assert bc["trangThai"] == "CHO_XU_LY" and bc["nguoiBaoCao"] is None
    assert [(c["monAn"]["tenMon"], c["ketQuaXuLy"]) for c in bc["chiTiet"]] == [("Bánh bèo", "CHO_XU_LY")]

    # đang có báo cáo chờ cho quán này -> không gửi tiếp
    r = _gui(client, h, d)
    assert r.status_code == 409 and r.json()["code"] == "BAO_CAO_DANG_CHO"
    assert client.get("/api/v1/users/me/bao-cao", headers=h).json()["total"] == 1


def test_gui_bao_cao_validate(client, db_session, user_token):
    d = tao_du_lieu(db_session)
    h = auth_header(user_token)
    # chè bắp không có ở quán "gan"
    r = _gui(client, h, d, mon=("che_chay",))
    assert r.status_code == 400 and r.json()["code"] == "MON_KHONG_THUOC_QUAN"
    assert _gui(client, h, d, lyDo="").status_code == 422
    assert _gui(client, {}, d).status_code == 401
    # báo cáo chỉ về quán, không kèm món
    assert _gui(client, h, d, mon=()).status_code == 201


def test_admin_xu_ly_go_mon_va_an_quan(client, db_session, user_token, admin_user):
    d = tao_du_lieu(db_session)
    bc = _gui(client, auth_header(user_token), d, mon=("banh_beo", "bun_bo")).json()
    ha = auth_header(_admin_token(client))

    ds = client.get(URL_ADMIN, params={"trangThai": "CHO_XU_LY"}, headers=ha).json()
    assert ds["total"] == 1 and ds["items"][0]["nguoiBaoCao"]["email"] == "user@test.com"
    ct = {c["monAn"]["tenMon"]: c["idChiTietBaoCao"] for c in ds["items"][0]["chiTiet"]}

    # thiếu kết quả cho 1 món -> 400
    thieu = {"chiTiet": [{"idChiTietBaoCao": ct["Bánh bèo"], "ketQua": "VI_PHAM"}]}
    r = client.post(f"{URL_ADMIN}/{bc['idBaoCao']}/xu-ly", json=thieu, headers=ha)
    assert r.status_code == 400 and r.json()["code"] == "KET_QUA_KHONG_KHOP"

    body = {
        "chiTiet": [
            {"idChiTietBaoCao": ct["Bánh bèo"], "ketQua": "VI_PHAM"},
            {"idChiTietBaoCao": ct["Bún bò Huế"], "ketQua": "KHONG_VI_PHAM"},
        ],
        "anQuan": True,
        "ketQuaXuLy": "Đã gỡ bánh bèo và ẩn quán",
    }
    r = client.post(f"{URL_ADMIN}/{bc['idBaoCao']}/xu-ly", json=body, headers=ha)
    assert r.status_code == 200, r.text
    assert r.json()["trangThai"] == "DA_XU_LY" and r.json()["xuLyLuc"] and r.json()["diaDiem"]["trangThai"] == "hidden"

    history = client.get(f"{URL_ADMIN}/quan/{d['gan'].idDiaDiem}/thong-ke", headers=ha).json()
    assert history["trangThai"] == "hidden" and history["soDaXuLy"] == 1
    assert client.get(URL_ADMIN + "/theo-quan", headers=ha).json()["items"][0]["trangThai"] == "hidden"

    db_session.expire_all()
    assert _id_link(db_session, d["banh_beo"], d["gan"]) is None  # đã gỡ
    assert _id_link(db_session, d["bun_bo"], d["gan"]) is not None  # giữ nguyên
    assert db_session.get(DiaDiem, d["gan"].idDiaDiem).trangThai == "hidden"
    assert client.get(f"/api/v1/dia-diem/{d['gan'].idDiaDiem}").status_code == 404

    r = client.post(f"{URL_ADMIN}/{bc['idBaoCao']}/xu-ly", json=body, headers=ha)
    assert r.status_code == 409 and r.json()["code"] == "BAO_CAO_DA_XU_LY"
    # người báo cáo thấy kết quả
    cua_toi = client.get("/api/v1/users/me/bao-cao", headers=auth_header(user_token)).json()["items"][0]
    assert cua_toi["ketQuaXuLy"] == "Đã gỡ bánh bèo và ẩn quán"
    assert {c["ketQuaXuLy"] for c in cua_toi["chiTiet"]} == {"VI_PHAM", "KHONG_VI_PHAM"}


def test_pipeline_khong_gan_lai_mon_vi_pham(client, db_session, user_token, admin_user, monkeypatch):
    d = tao_du_lieu(db_session)
    bc = _gui(client, auth_header(user_token), d).json()
    ha = auth_header(_admin_token(client))
    body = {"chiTiet": [{"idChiTietBaoCao": bc["chiTiet"][0]["idChiTietBaoCao"], "ketQua": "VI_PHAM"}]}
    assert client.post(f"{URL_ADMIN}/{bc['idBaoCao']}/xu-ly", json=body, headers=ha).status_code == 200
    assert bao_cao_repo.mon_bi_go(db_session, d["banh_beo"].idMonAn, d["gan"].idDiaDiem)

    p = serper_service.chuan_hoa(
        {"placeId": "p_gan", "title": "Bún bò O Phượng", "latitude": 16.4650, "longitude": 107.5920, "rating": 4.7}
    )
    p["anh"] = "https://img/quan.jpg"
    monkeypatch.setattr(serper_service, "tim_anh", lambda *args: [])
    bc = thu_thap_service.BangChungQuan(tenDiaDiem=p["ten"], url="https://menu.vn", trichDan="Thực đơn")
    tk = thu_thap_service._thong_ke_quan()
    thu_thap_service._luu_quan(db_session, d["banh_beo"], p, 20, tk, bc)
    thu_thap_service._luu_quan(db_session, d["che_chay"], p, 20, tk, bc)
    db_session.commit()
    assert _id_link(db_session, d["banh_beo"], d["gan"]) is None
    assert _id_link(db_session, d["che_chay"], d["gan"]) is not None  # món khác vẫn gắn bình thường


def test_admin_bao_cao_quyen_va_404(client, user_token, admin_user):
    assert client.get(URL_ADMIN, headers=auth_header(user_token)).status_code == 403
    ha = auth_header(_admin_token(client))
    r = client.get(f"{URL_ADMIN}/00000000-0000-0000-0000-000000000000", headers=ha)
    assert r.status_code == 404 and r.json()["code"] == "BAO_CAO_NOT_FOUND"


def test_su_kien_bao_cao_va_ket_noi_lai(client, db_session, user_token, admin_user, monkeypatch):
    monkeypatch.setattr(su_kien_admin_service, "CHU_KY_DOC", 0)
    d = tao_du_lieu(db_session)
    user = auth_header(user_token)
    admin_token = security.create_access_token(admin_user.idNguoiDung)
    admin = auth_header(admin_token)
    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=admin_token)
    tao_phien = sessionmaker(bind=db_session.get_bind())
    dem = "/api/v1/admin/bao-cao/cho-xu-ly"
    stream_url = "/api/v1/admin/bao-cao/su-kien"

    assert client.get(stream_url).status_code == 401
    assert client.get(stream_url, headers=user).status_code == 403
    assert client.get(dem, headers=admin).json() == {"soChoXuLy": 0}

    async def doc_su_kien():
        luong = su_kien_admin_service.stream(tao_phien, creds, None)
        try:
            assert (await anext(luong)).startswith("id: 0\nevent: dong_bo\n")
            r = _gui(client, user, d)
            assert r.status_code == 201
            bao_cao = r.json()
            id_bao_cao = bao_cao["idBaoCao"]
            assert (await anext(luong)) == (
                f'id: 1\nevent: bao_cao_moi\ndata: {{"idBaoCao": "{id_bao_cao}"}}\n\n'
            )
        finally:
            await luong.aclose()

        assert client.get(dem, headers=admin).json() == {"soChoXuLy": 1}
        # Sự kiện của giao dịch bị rollback không được phát hoặc chiếm số thứ tự.
        su_kien_admin_repo.ghi(db_session, "bao_cao_moi", uuid.uuid4())
        db_session.rollback()
        response = client.post(
            f"/api/v1/admin/bao-cao/{id_bao_cao}/xu-ly",
            headers=admin,
            json={
                "chiTiet": [
                    {"idChiTietBaoCao": ct["idChiTietBaoCao"], "ketQua": "KHONG_VI_PHAM"}
                    for ct in bao_cao["chiTiet"]
                ],
                "anQuan": False,
            },
        )
        assert response.status_code == 200
        assert client.get(dem, headers=admin).json() == {"soChoXuLy": 0}

        luong = su_kien_admin_service.stream(tao_phien, creds, 1)
        try:
            assert (await anext(luong)).startswith("id: 1\nevent: dong_bo\n")
            assert (await anext(luong)) == (
                f'id: 2\nevent: bao_cao_da_xu_ly\ndata: {{"idBaoCao": "{id_bao_cao}"}}\n\n'
            )
        finally:
            await luong.aclose()

    asyncio.run(doc_su_kien())


def test_canh_bao_va_bo_qua(client, db_session, user_token, admin_user):
    d = tao_du_lieu(db_session)
    admin = auth_header(security.create_access_token(admin_user.idNguoiDung))
    user = auth_header(user_token)
    first = _gui(client, user, d).json()
    assert "soNguoiBaoCao" not in first
    url = f"{URL_ADMIN}/{first['idBaoCao']}"
    for i in range(2, 7):
        token = client.post("/api/v1/auth/register", json={
            "email": f"u{i}@test.com", "matKhau": "password123", "hoTen": f"User {i}",
        }).json()["accessToken"]
        last = _gui(client, auth_header(token), d, mon=()).json()
        detail = client.get(url, headers=admin).json()
        assert detail["soNguoiBaoCao"] == i
        assert detail["canXemXet"] == (i >= 5)
        assert detail["nguongCanhBao"] == 5
    events = su_kien_admin_repo.doc_sau(db_session, 0)
    assert [e.loai for e in events] == ["bao_cao_moi"] * 4 + ["bao_cao_dat_nguong", "bao_cao_moi"]
    assert _gui(client, user, d, idDiaDiem=str(d["xa"].idDiaDiem)).status_code == 201
    # Cố định thời gian để kiểm tra chuông lấy bài mới nhất, kể cả khi quán chưa đạt ngưỡng.
    xa = db_session.scalar(select(BaoCao).where(BaoCao.idDiaDiem == d["xa"].idDiaDiem))
    xa.ngayTao = datetime(2099, 1, 1)
    db_session.commit()
    latest = client.get(URL_ADMIN + "?trangThai=CHO_XU_LY&size=1&uuTienCanXemXet=false", headers=admin).json()
    assert latest["items"][0]["idBaoCao"] == str(xa.idBaoCao)
    page = client.get(URL_ADMIN + "?trangThai=CHO_XU_LY&size=1", headers=admin).json()
    assert page["total"] == 7 and page["items"][0]["soNguoiBaoCao"] == 6
    for sort, expected in (("tong", "gan"), ("gan_day", "gan"), ("moi_nhat", "xa"), ("uu_tien", "gan")):
        ranked = client.get(URL_ADMIN + "/theo-quan", params={"sapXep": sort, "size": 1}, headers=admin).json()
        assert ranked["total"] == 2 and ranked["items"][0]["idDiaDiem"] == str(d[expected].idDiaDiem)
    groups = URL_ADMIN + "/can-xem-xet"
    assert client.get(groups + "?q=Phượng", headers=admin).json()["items"][0]["soNguoiBaoCao"] == 6
    assert client.get(groups + "?q=Bánh", headers=admin).json()["total"] == 0
    assert client.get(URL_ADMIN + "?q=Bánh", headers=admin).json()["total"] == 1
    assert client.get(URL_ADMIN, params={"idDiaDiem": str(d["gan"].idDiaDiem)}, headers=admin).json()["total"] == 6
    assert client.post(url + "/bo-qua", json={}, headers=user).status_code == 403
    assert client.post(url + "/bo-qua", json={"anQuan": True}, headers=admin).status_code == 422
    assert client.post(f"{URL_ADMIN}/{last['idBaoCao']}/xu-ly", json={}, headers=admin).status_code == 200
    assert client.get(URL_ADMIN + "/thong-ke", headers=admin).json() == {
        "soChoXuLy": 6, "soQuanCanXemXet": 1, "soDaXuLy": 1, "soQuanUuTien": 1, "soQuanBaoCaoNhieu": 1,
    }
    result = client.post(url + "/bo-qua", json={"ketQuaXuLy": "Thiếu thông tin"}, headers=admin).json()
    assert result["trangThai"] == "BO_QUA" and result["xuLyLuc"]
    assert result["chiTiet"][0]["ketQuaXuLy"] == "BO_QUA"
    assert result["soNguoiBaoCao"] == 4 and not result["canXemXet"]
    assert result["diaDiem"]["trangThai"] == "active" and _id_link(db_session, d["banh_beo"], d["gan"])
    assert client.get(groups, headers=admin).json()["total"] == 1
    assert client.get(URL_ADMIN + "?trangThai=BO_QUA", headers=admin).json()["items"][0]["ketQuaXuLy"] == "Thiếu thông tin"
    assert su_kien_admin_repo.doc_sau(db_session, 8)[0].loai == "bao_cao_bo_qua"
    for action in ("xu-ly", "bo-qua"):
        assert client.post(f"{url}/{action}", json={}, headers=admin).status_code == 409
    assert _gui(client, user, d).status_code == 201
    assert su_kien_admin_repo.doc_sau(db_session, 9)[0].loai == "bao_cao_dat_nguong"


def test_lich_su_quan(client, db_session, user_token, admin_user):
    from datetime import timedelta
    from sqlalchemy import func

    d = tao_du_lieu(db_session)
    admin = auth_header(security.create_access_token(admin_user.idNguoiDung))
    user = auth_header(user_token)
    quan = str(d["gan"].idDiaDiem)
    stats = f"{URL_ADMIN}/quan/{quan}/thong-ke"
    groups = URL_ADMIN + "/theo-quan"
    for url in (stats, groups):
        assert client.get(url, headers=user).status_code == 403
    assert client.get(stats, headers=admin).status_code == 404
    for i in range(6):
        report = _gui(client, user, d).json()
        assert "thongKeQuan" not in report
        url = f"{URL_ADMIN}/{report['idBaoCao']}"
        if i == 4:
            current = client.get(url, headers=admin).json()["thongKeQuan"]
            assert current["baoCaoNhieu"] and not current["canXemXet"]
            assert current["soChoXuLy"] == 1 and current["soBoQua"] == 4
            assert current["tongNguoi"] == current["soNguoiGanDay"] == 1
        assert client.post(url + "/bo-qua", json={}, headers=admin).status_code == 200
    events = su_kien_admin_repo.doc_sau(db_session, 0)
    assert [e.loai for e in events[::2]] == ["bao_cao_moi"] * 4 + ["bao_cao_nhieu", "bao_cao_moi"]
    data = client.get(stats, headers=admin).json()
    assert data["soBoQua"] == data["tongDon"] == data["lyDoPhoBien"][0]["soLan"] == 6
    assert client.get(groups + "?muc=nhieu", headers=admin).json()["total"] == 1
    assert client.get(groups + "?muc=uu_tien", headers=admin).json()["total"] == 0
    assert client.get(URL_ADMIN + "/can-xem-xet", headers=admin).json()["total"] == 1
    for bc in db_session.scalars(select(BaoCao)):
        bc.ngayTao = db_session.scalar(select(func.now())) - timedelta(days=31)
    db_session.commit()
    data = client.get(stats, headers=admin).json()
    assert not data["baoCaoNhieu"] and data["soLuotGanDay"] == 0 and data["tongDon"] == 6
    assert client.get(groups + "?muc=binh_thuong", headers=admin).json()["total"] == 1
    assert client.get(URL_ADMIN + "/can-xem-xet", headers=admin).json()["total"] == 0
    page = client.get(URL_ADMIN, params={"idDiaDiem": quan, "trangThai": "BO_QUA", "size": 2}, headers=admin).json()
    assert page["total"] == 6 and len(page["items"]) == 2
