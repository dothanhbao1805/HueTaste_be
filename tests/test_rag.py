"""RAG cho chatbot: lập chỉ mục vector món/quán và tool tim_theo_y_nghia (embedding luôn giả, không gọi mạng)."""
import pytest
from sqlalchemy import func, select

from app.core.exceptions import ExternalServiceError
from app.models import VectorNoiDung
from app.services import embedding_service, gemini_service, thu_thap_service, vector_service
from tests.conftest import NHUNG_THAT, auth_header
from tests.du_lieu_mau import tao_du_lieu

URL = "/api/v1/tro-chuyen"

# Vector giả theo "chủ đề" để kiểm tra xếp hạng: món nước nóng / bánh / đồ ngọt
_CHU_DE = {
    "Bún bò Huế": [1.0, 0.0, 0.0],
    "Bánh bèo": [0.0, 1.0, 0.0],
    "Chè bắp": [0.0, 0.0, 1.0],
    "ấm bụng": [0.95, 0.3, 0.0],
}


def _nhung_theo_chu_de(van_ban, task_type, timeout=None, **kw):
    ket_qua = []
    for t in van_ban:
        # quán: theo món đầu tiên trong danh sách món bán; không khớp gì thì vector "lạc đề"
        khop = next((v for k, v in _CHU_DE.items() if k in t), [0.0, 0.0, 0.0, 1.0])
        ket_qua.append(embedding_service.chuan_hoa((khop + [0.0])[:4]))
    return ket_qua


@pytest.fixture()
def du_lieu(db_session):
    return tao_du_lieu(db_session)


def test_chuan_hoa_va_cosine():
    a = embedding_service.chuan_hoa([3.0, 4.0])
    assert a == pytest.approx([0.6, 0.8])
    assert embedding_service.chuan_hoa([0.0, 0.0]) == [0.0, 0.0]


def test_nhung_cho_quota_khi_429(monkeypatch):
    """Lập chỉ mục gặp 429 thì chờ rồi gửi lại; chatbot (cho_quota=False) báo lỗi ngay."""
    that = embedding_service
    monkeypatch.setattr(that, "nhung", NHUNG_THAT)
    monkeypatch.setattr(that.settings, "GEMINI_API_KEY", "k")
    ngu = []
    monkeypatch.setattr(that.time, "sleep", ngu.append)
    tra_ve = []

    class R:
        def __init__(self, code, data):
            self.status_code, self._d, self.text = code, data, ""

        def json(self):
            return self._d

    def post(url, **kw):
        return tra_ve.pop(0)

    monkeypatch.setattr(that.httpx, "post", post)
    tra_ve[:] = [R(429, {}), R(200, {"embeddings": [{"values": [3.0, 4.0]}]})]
    assert that.nhung(["a"], that.TAI_LIEU, cho_quota=True) == [pytest.approx([0.6, 0.8])]
    assert ngu == [60]

    tra_ve[:] = [R(429, {})]
    with pytest.raises(ExternalServiceError):
        that.nhung(["a"], that.CAU_HOI)


def test_van_ban_mon_du_thong_tin(db_session, du_lieu):
    kq = vector_service.cap_nhat_chi_muc(db_session)
    # 3 món active + 2 quán; món unverified không được nhúng
    assert kq == {"monAn": 3, "diaDiem": 2, "khongDoi": 0}
    bun_bo = db_session.scalar(select(VectorNoiDung).where(VectorNoiDung.idMonAn == du_lieu["bun_bo"].idMonAn))
    for cum in ("Bún bò Huế", "Bún - Bánh canh - Mì", "Thịt bò", "Cay", "Món nước", "bữa sáng", "trời lạnh", "40.000đ"):
        assert cum in bun_bo.noiDungNhung
    che = db_session.scalar(select(VectorNoiDung).where(VectorNoiDung.idMonAn == du_lieu["che_chay"].idMonAn))
    assert "Ăn chay" in che.noiDungNhung
    quan = db_session.scalar(select(VectorNoiDung).where(VectorNoiDung.idDiaDiem == du_lieu["gan"].idDiaDiem))
    assert "Bún bò Huế" in quan.noiDungNhung and "Bánh bèo" in quan.noiDungNhung
    assert db_session.scalar(select(func.count()).where(VectorNoiDung.idMonAn == du_lieu["bi_an"].idMonAn)) == 0


def test_khong_nhung_lai_khi_noi_dung_khong_doi(db_session, du_lieu, monkeypatch):
    vector_service.cap_nhat_chi_muc(db_session)
    so_lan = []
    goc = embedding_service.nhung
    monkeypatch.setattr(embedding_service, "nhung", lambda vb, *a, **kw: (so_lan.append(len(vb)), goc(vb, *a, **kw))[1])

    assert vector_service.cap_nhat_chi_muc(db_session) == {"monAn": 0, "diaDiem": 0, "khongDoi": 5}
    assert so_lan == []  # không gọi API

    du_lieu["bun_bo"].moTa = "Nước dùng hầm xương, thơm sả"
    db_session.commit()
    assert vector_service.cap_nhat_chi_muc(db_session) == {"monAn": 1, "diaDiem": 0, "khongDoi": 4}
    assert so_lan == [1]


def test_tim_xep_hang_loc_nguong_va_mon_an(db_session, du_lieu, monkeypatch):
    monkeypatch.setattr(embedding_service, "nhung", _nhung_theo_chu_de)
    vector_service.cap_nhat_chi_muc(db_session)

    mon, quan = vector_service.tim(db_session, "món ấm bụng ngày mưa")
    # cosine: bún bò ~0.95, bánh bèo ~0.3 (dưới ngưỡng 0.6), chè 0
    assert [m.tenMon for m, _ in mon] == ["Bún bò Huế"]
    assert mon[0][1] == pytest.approx(0.95, abs=0.01)
    # quán đầu tiên bán bún bò (món đặc trưng đứng trước) -> vector giống bún bò
    assert [q.tenDiaDiem for q, _ in quan] == ["Bún bò O Phượng"]

    du_lieu["bun_bo"].trangThai = "hidden"
    db_session.commit()
    mon, _ = vector_service.tim(db_session, "món ấm bụng ngày mưa", tim_quan=False)
    assert mon == []  # món bị ẩn không bao giờ được trả về


def test_vector_khac_model_bi_bo_qua(db_session, du_lieu, monkeypatch):
    monkeypatch.setattr(embedding_service, "nhung", _nhung_theo_chu_de)
    vector_service.cap_nhat_chi_muc(db_session)
    monkeypatch.setattr(vector_service.settings, "EMBEDDING_SO_CHIEU", 1536)
    assert vector_service.tim(db_session, "món ấm bụng") == ([], [])
    # lần lập chỉ mục sau nhúng lại toàn bộ theo model mới
    assert vector_service.cap_nhat_chi_muc(db_session)["monAn"] == 3


def test_loi_embedding_khong_lam_hong_pipeline(db_session, du_lieu, monkeypatch):
    def _loi(*a, **kw):
        raise ExternalServiceError("Gemini Embedding lỗi HTTP 503", "EMBEDDING_LOI")

    monkeypatch.setattr(embedding_service, "nhung", _loi)
    thu_thap_service._cap_nhat_vector_an_toan(db_session)  # không ném lỗi
    assert db_session.scalar(select(func.count()).select_from(VectorNoiDung)) == 0


def test_chatbot_goi_tool_tim_theo_y_nghia(client, user_token, db_session, du_lieu, monkeypatch):
    monkeypatch.setattr(embedding_service, "nhung", _nhung_theo_chu_de)
    vector_service.cap_nhat_chi_muc(db_session)

    kich_ban = [
        [{"functionCall": {"name": "tim_theo_y_nghia", "args": {"cauHoi": "món ấm bụng", "loai": "tat_ca"}}}],
        [{"text": "Trời mưa thì bún bò Huế là hợp nhất."}],
    ]
    cuoc_goi = []

    def _chat(system, contents, tools=None, **kw):
        cuoc_goi.append(contents[-1])
        return kich_ban.pop(0)

    monkeypatch.setattr(gemini_service, "chat", _chat)
    h = auth_header(user_token)
    id_cuoc = client.post(URL, headers=h).json()["idCuocTroChuyen"]
    r = client.post(f"{URL}/{id_cuoc}/tin-nhan", headers=h, json={"noiDung": "Mưa quá, ăn gì cho ấm bụng?"})
    assert r.status_code == 200
    body = r.json()
    assert [m["monAn"]["tenMon"] for m in body["monAn"]] == ["Bún bò Huế"]
    assert [d["diaDiem"]["tenDiaDiem"] for d in body["diaDiem"]] == ["Bún bò O Phượng"]
    assert all(m["idGoiY"] is None for m in body["monAn"])  # kết quả tìm kiếm: chỉ trả thẻ, không lưu GoiY

    phan_hoi = cuoc_goi[1]["parts"][0]["functionResponse"]
    assert phan_hoi["name"] == "tim_theo_y_nghia"
    assert phan_hoi["response"]["monAn"][0]["tenMon"] == "Bún bò Huế"
    assert phan_hoi["response"]["monAn"][0]["doPhuHop"] == "95%"


def test_tool_tim_theo_y_nghia_thieu_cau_hoi_va_khong_khop(client, user_token, db_session, du_lieu, monkeypatch):
    monkeypatch.setattr(embedding_service, "nhung", _nhung_theo_chu_de)
    vector_service.cap_nhat_chi_muc(db_session)
    from app.models import NguoiDung
    from app.services.tro_chuyen_service import _PhienTool

    phien = _PhienTool(db_session, db_session.scalar(select(NguoiDung)), None, None)
    assert phien.chay("tim_theo_y_nghia", {}) == {"loi": "Cần mô tả nhu cầu để tìm"}
    kq = phien.chay("tim_theo_y_nghia", {"cauHoi": "điện thoại giá rẻ"})
    assert kq["monAn"] == [] and "ghiChu" in kq
