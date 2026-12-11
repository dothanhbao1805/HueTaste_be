import json
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.core.constants import LoaiThuThap
from app.models import DanhMucMonAn, MonAn
from app.services import dich_mon_an_service, dinh_duong_service, nguon_dinh_duong_service, serper_service, worker_service
from scripts import worker

_MON = "Bún bò Huế"
_URL = "https://example.org/cong-thuc/bun-bo-hue"
_URL_BANG = "https://dulieuphapluat.vn/cong-cu/gia-tri-dinh-duong-mon-an/bun-bo-hue.html"


def _html(*, ten=_MON, co_so="100 g", huong_dan="Nấu nước dùng và cho bún, bò vào tô.", **chi_so):
    recipe = {
        "@type": "Recipe", "name": ten, "recipeInstructions": huong_dan,
        "nutrition": {"@type": "NutritionInformation", "servingSize": co_so, **chi_so},
    }
    ld = json.dumps({"@context": "https://schema.org", "@graph": [recipe]}, ensure_ascii=False)
    return f'<html><script type="application/ld+json">{ld}</script></html>'


def _bang_html(*, ten=_MON, co_so="250 g", mo_ta="Mỗi 250 g thành phẩm", muc_con=""):
    return f"""
    <h1>{ten} bao nhiêu calo? Giá trị dinh dưỡng chi tiết</h1>
    <p>{mo_ta} có các chỉ số dưới đây.</p>
    <h2>Bảng thành phần dinh dưỡng trong {co_so}</h2>
    {muc_con}
    <table>
      <thead><tr><th>Thành phần</th><th>Hàm lượng</th><th>Đơn vị</th></tr></thead>
      <tbody>
        <tr><td>Năng lượng (Energy)</td><td><b>320</b></td><td>kcal</td></tr>
        <tr><td>Chất đạm (Protein)</td><td>17,5</td><td>g</td></tr>
        <tr><td>Chất béo bão hòa</td><td>3</td><td>g</td></tr>
      </tbody>
    </table>"""


@pytest.fixture
def danh_muc(db_session):
    dm = DanhMucMonAn(tenDanhMuc="Món Huế")
    db_session.add(dm)
    db_session.commit()
    return dm.idDanhMucMonAn


@pytest.fixture
def nha_cung_cap(monkeypatch):
    state = {"ma": 200, "trang": None, "bang": None, "goi_search": [], "goi_trang": []}
    monkeypatch.setattr(settings, "SERPER_API_KEY", "key-gia")

    def post(url, *, json, headers, timeout):
        assert url == "https://google.serper.dev/search"
        assert headers["X-API-KEY"] == "key-gia"
        assert json["gl"] == "vn" and json["hl"] == "vi"
        state["goi_search"].append(json["q"])
        link = _URL_BANG if json["q"].startswith("site:") and state["bang"] else _URL
        return httpx.Response(state["ma"], request=httpx.Request("POST", url), json={
            "organic": [{"link": link, "snippet": "100 g bún bò Huế có 999 kcal và 20 g đạm"}]
        })

    def tai_trang(link):
        state["goi_trang"].append(link)
        html = state["bang"] if link == _URL_BANG else state["trang"]
        return (link, html) if html is not None else None

    monkeypatch.setattr(serper_service.httpx, "post", post)
    monkeypatch.setattr(nguon_dinh_duong_service, "tai_trang", tai_trang)
    return state


def _them_mon(db, id_dm, ten=_MON, **fields):
    mon = MonAn(idDanhMucMonAn=id_dm, tenMon=ten, tenChuanHoa=ten.casefold(), trangThai="active", **fields)
    db.add(mon)
    db.commit()
    return mon


def _chay(db):
    return dinh_duong_service.chay(sessionmaker(bind=db.get_bind()), so_mon=10)


def test_nguon_co_khoi_luong_va_giu_du_lieu_khi_chay_lai(client, db_session, danh_muc, nha_cung_cap):
    mon = _them_mon(db_session, danh_muc)
    nha_cung_cap["trang"] = _html(co_so="1 tô (250 g)", calories="320 kcal", proteinContent="17.5 g", fatContent="0 g")
    assert _chay(db_session)["daLuu"] == 1
    assert nha_cung_cap["goi_trang"] == [_URL]
    assert f'"{_MON}"' in nha_cung_cap["goi_search"][0]
    nha_cung_cap["ma"] = 503
    assert _chay(db_session)["loiSerper"] == 0
    assert len(nha_cung_cap["goi_search"]) == 1

    mon_khac = _them_mon(db_session, danh_muc, "Bánh bèo")
    assert _chay(db_session)["loiSerper"] == 1  # lỗi tìm món khác không xoá bản ghi đã lưu
    assert len(nha_cung_cap["goi_search"]) == 2
    db_session.refresh(mon)
    db_session.refresh(mon_khac)
    assert mon.nangLuongKcal == Decimal("128")
    assert mon_khac.lanTraDinhDuong is None  # Serper lỗi, lô sau có thể thử lại ngay
    r = client.get(f"/api/v1/mon-an/{mon.idMonAn}")
    assert r.status_code == 200
    assert r.json()["dinhDuong"] == {
        "khoiLuongG": 100, "nangLuongKcal": 128, "damG": 7,
        "carbohydrateG": None, "chatBeoG": 0, "nguon": _URL,
    }
    assert len(nha_cung_cap["goi_search"]) == 2


@pytest.mark.parametrize("trang", [
    _html(ten="Bún bò Nam Bộ", calories="125 kcal"),
    _html(co_so="1 tô", calories="125 kcal"),
    _html(co_so=None, calories="125 kcal"),
    _html(co_so="100 g", calories="125", proteinContent=7),
    _html(co_so="1 tô (100 g thịt sống)", calories="125 kcal"),
    _html(huong_dan=None, calories="125 kcal"),
    "<html><p>Đây là trang danh sách, không có dữ liệu gắn với công thức.</p></html>",
    None,
])
def test_tu_choi_nguon_thieu_bang_chung(client, db_session, danh_muc, nha_cung_cap, trang):
    mon = _them_mon(db_session, danh_muc)
    nha_cung_cap["trang"] = trang
    r = client.get(f"/api/v1/mon-an/{mon.idMonAn}")
    assert r.json()["dinhDuong"] is None and not nha_cung_cap["goi_search"]
    assert _chay(db_session)["chuaCoNguon"] == 1
    db_session.refresh(mon)
    assert mon.nguonDinhDuong is None and mon.lanTraDinhDuong is not None
    assert _chay(db_session)["chuaCoNguon"] == 0
    assert len(nha_cung_cap["goi_search"]) == 2
    assert client.get(f"/api/v1/mon-an/{mon.idMonAn}").json()["dinhDuong"] is None


def test_them_dinh_duong_tu_bang_html(client, db_session, danh_muc, nha_cung_cap):
    mon = _them_mon(db_session, danh_muc)
    nha_cung_cap["bang"] = _bang_html()
    assert _chay(db_session)["daLuu"] == 1
    assert nha_cung_cap["goi_trang"] == [_URL, _URL_BANG]
    assert nha_cung_cap["goi_search"][1].startswith("site:")
    db_session.refresh(mon)
    r = client.get(f"/api/v1/mon-an/{mon.idMonAn}")
    assert r.status_code == 200
    assert r.json()["dinhDuong"] == {
        "khoiLuongG": 100, "nangLuongKcal": 128, "damG": 7,
        "carbohydrateG": None, "chatBeoG": None, "nguon": _URL_BANG,
    }


@pytest.mark.parametrize("table", [
    _bang_html(ten="Bún bò Nam Bộ"),
    _bang_html(co_so="1 tô"),
    _bang_html(mo_ta="Mỗi 250 g nguyên liệu sống"),
    _bang_html(mo_ta="Mỗi 100 g thành phẩm"),
    _bang_html(muc_con="<h3>Thành phần dinh dưỡng của thịt bò</h3>"),
    _bang_html().replace("<td>kcal</td>", "<td></td>").replace("<td>g</td>", "<td></td>"),
])
def test_tu_choi_bang_html_thieu_bang_chung(table):
    assert nguon_dinh_duong_service.trich_xuat(table, _MON) == {}


def test_thu_lai_sau_thoi_gian_cho(db_session, danh_muc, nha_cung_cap):
    lan_cuoi = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=8)
    mon = _them_mon(db_session, danh_muc, lanTraDinhDuong=lan_cuoi)
    nha_cung_cap["trang"] = _html(co_so="trên 100 gam", carbohydrateContent="20,5 g")
    assert _chay(db_session)["daLuu"] == 1
    db_session.refresh(mon)
    assert mon.carbohydrateG == Decimal("20.5")
    assert mon.nangLuongKcal is None


def test_tra_lai_theo_id_chi_chon_mon_duoc_chi_dinh(db_session, danh_muc, nha_cung_cap):
    hom_nay = datetime.now(timezone.utc).replace(tzinfo=None)
    mon = _them_mon(db_session, danh_muc, lanTraDinhDuong=hom_nay)
    _them_mon(db_session, danh_muc, "Bánh nậm")
    da_co = _them_mon(db_session, danh_muc, "Bún hến", nangLuongKcal=120, nguonDinhDuong=_URL)
    nha_cung_cap["trang"] = _html(calories="150 kcal")
    ket_qua = dinh_duong_service.chay(
        sessionmaker(bind=db_session.get_bind()), so_mon=2, ids_mon=[mon.idMonAn, da_co.idMonAn]
    )
    assert ket_qua["daLuu"] == 1
    assert len(nha_cung_cap["goi_search"]) == 1 and _MON in nha_cung_cap["goi_search"][0]
    db_session.refresh(mon)
    db_session.refresh(da_co)
    assert mon.nangLuongKcal == 150 and da_co.nangLuongKcal == 120


def test_het_gio_khi_tra_khong_bat_mon_cho_bay_ngay(db_session, danh_muc, nha_cung_cap, monkeypatch):
    mon = _them_mon(db_session, danh_muc)
    thoi_diem = iter([0, 2])
    with monkeypatch.context() as patch:
        patch.setattr(dinh_duong_service.time, "monotonic", lambda: next(thoi_diem))
        patch.setattr(dinh_duong_service, "tra_cuu", lambda _: None)
        kq = dinh_duong_service.chay(sessionmaker(bind=db_session.get_bind()), so_mon=1, han_chot=1)
    db_session.refresh(mon)
    assert kq["hetGio"] == 1 and kq["chuaTra"] == 1 and kq["chuaCoNguon"] == 0
    assert mon.lanTraDinhDuong is None


def test_tai_trang_kiem_tra_url_sau_chuyen_huong(monkeypatch):
    urls = []
    client_that = httpx.Client

    def phan_hoi(req):
        urls.append(str(req.url))
        assert req.headers["Host"] == "example.org"
        assert req.extensions["sni_hostname"] == "example.org"
        return httpx.Response(302, headers={"Location": "https://127.0.0.1/trang"})

    monkeypatch.setattr(nguon_dinh_duong_service.socket, "getaddrinfo", lambda host, *args: [
        (None, None, None, "", ("93.184.215.14" if host == "example.org" else "127.0.0.1", 443))
    ])
    monkeypatch.setattr(httpx, "Client", lambda **kw: client_that(transport=httpx.MockTransport(phan_hoi), **kw))
    assert nguon_dinh_duong_service.tai_trang(_URL) is None
    assert urls == ["https://93.184.215.14/cong-thuc/bun-bo-hue"]


def test_tai_trang_doc_html_va_giu_url_nguon(monkeypatch):
    client_that = httpx.Client
    html = _html(calories="150 kcal")
    transport = httpx.MockTransport(lambda req: httpx.Response(
        200, stream=httpx.ByteStream(html.encode()), headers={"Content-Type": "text/html; charset=utf-8"}
    ))
    monkeypatch.setattr(httpx, "Client", lambda **kw: client_that(transport=transport, **kw))
    monkeypatch.setattr(nguon_dinh_duong_service, "_ip_cong_khai", lambda host: "93.184.215.14")
    assert nguon_dinh_duong_service.tai_trang(_URL) == (_URL, html)


@pytest.mark.parametrize(("key", "lich", "co_lich"), [
    ("key-gia", "0 4 * * *", True), ("key-gia", "", False), ("", "0 4 * * *", False),
])
def test_worker_len_lich_tra_dinh_duong(monkeypatch, key, lich, co_lich):
    jobs = {}

    class SchedulerGia:
        def __init__(self, *, timezone):
            assert timezone == worker.TZ

        def add_job(self, ham, trigger, *, id, **options):
            jobs[id] = ham, trigger, options

        def start(self):
            pass

    monkeypatch.setattr(settings, "SERPER_API_KEY", key)
    monkeypatch.setattr(settings, "LICH_DINH_DUONG", lich)
    monkeypatch.setattr(worker, "BlockingScheduler", SchedulerGia)
    monkeypatch.setattr(sys, "argv", ["worker"])
    worker.main()
    for id_tac_vu, loai in (("thu_thap_mon_an", LoaiThuThap.MON_AN), ("thu_thap_dia_diem", LoaiThuThap.DIA_DIEM)):
        ham, _, options = jobs[id_tac_vu]
        assert ham == worker_service.thu_thap and options["args"] == [loai]
    assert jobs["dich_mon_an"][0] == dich_mon_an_service.chay
    assert ("dinh_duong" in jobs) == co_lich
    if co_lich:
        ham, trigger, options = jobs["dinh_duong"]
        assert ham == worker_service.bo_sung_dinh_duong
        assert str(trigger.timezone) == worker.TZ and options["max_instances"] == 1
