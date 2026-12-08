"""RAG cho chatbot: tìm món/quán theo NGHĨA của câu hỏi thay vì theo từ khoá.

Hai bước:
1. Lập chỉ mục (`cap_nhat_chi_muc`, chạy sau pipeline hoặc bằng scripts.tao_vector): ghép thông tin mỗi món/quán
   thành một đoạn văn, nhúng thành vector, lưu vào VectorNoiDung. Đoạn văn không đổi (cùng maBam) thì bỏ qua.
2. Truy xuất (`tim`, tool `tim_theo_y_nghia` của chatbot): nhúng câu hỏi, so cosine với mọi vector, lấy các món/quán
   giống nhất vượt ngưỡng RAG_NGUONG_GIONG. Chatbot (Gemini) diễn đạt câu trả lời từ kết quả này.
"""
import hashlib
import json
import logging
import uuid

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.constants import TEN_BUOI, ThoiTiet
from app.models.dia_diem import DiaDiem
from app.models.mon_an import MonAn
from app.models.vector_noi_dung import VectorNoiDung
from app.repositories import mon_an_repo, vector_repo
from app.services import embedding_service

logger = logging.getLogger(__name__)

TEN_THOI_TIET = {
    ThoiTiet.NONG: "trời nóng",
    ThoiTiet.MAT: "trời mát",
    ThoiTiet.LANH: "trời lạnh",
    ThoiTiet.MUA: "trời mưa",
}


def _ten_model() -> str:
    # đổi model hoặc số chiều thì vector cũ không so được với câu hỏi mới -> coi như cần nhúng lại
    return f"{settings.GEMINI_MODEL_EMBEDDING}:{settings.EMBEDDING_SO_CHIEU}"


def _ma_bam(van_ban: str) -> str:
    return hashlib.sha256(van_ban.encode("utf-8")).hexdigest()


def _ten_csv(csv: str | None, ten: dict) -> list[str]:
    ket_qua = []
    for gia_tri in (csv or "").split(","):
        gia_tri = gia_tri.strip()
        try:
            ket_qua.append(ten[gia_tri])
        except KeyError:
            continue
    return ket_qua


def van_ban_mon(
    mon: MonAn,
    danh_muc: str | None,
    nguyen_lieu: list[str],
    huong_vi: list[str],
    che_do_an: list[str],
) -> str:
    """Đoạn văn đem nhúng cho một món. Càng giàu thông tin thì tìm theo nghĩa càng trúng."""
    dong = [f"Món {mon.tenMon}" + (f" ({danh_muc})" if danh_muc else "") + "."]
    if mon.moTa:
        dong.append(mon.moTa.strip())
    if nguyen_lieu:
        dong.append("Nguyên liệu: " + ", ".join(nguyen_lieu) + ".")
    if huong_vi:
        dong.append("Hương vị, kiểu món: " + ", ".join(huong_vi) + ".")
    if che_do_an:
        dong.append("Phù hợp chế độ ăn: " + ", ".join(che_do_an) + ".")
    buoi = _ten_csv(mon.buoiPhuHop, {b.value: t for b, t in TEN_BUOI.items()})
    if buoi:
        dong.append("Hợp để ăn: " + ", ".join(buoi) + ".")
    thoi_tiet = _ten_csv(mon.thoiTietPhuHop, {t.value: ten for t, ten in TEN_THOI_TIET.items()})
    if thoi_tiet:
        dong.append("Hợp khi: " + ", ".join(thoi_tiet) + ".")
    if mon.giaThamKhaoTu:
        dong.append(f"Giá khoảng {int(mon.giaThamKhaoTu):,}đ.".replace(",", "."))
    return " ".join(dong)


def van_ban_quan(dd: DiaDiem, mon_ban: list[str]) -> str:
    dong = [f"Quán {dd.tenDiaDiem}."]
    if dd.diaChi:
        dong.append(f"Địa chỉ: {dd.diaChi}.")
    if mon_ban:
        dong.append("Bán các món: " + ", ".join(mon_ban[:15]) + ".")
    return " ".join(dong)


def cap_nhat_chi_muc(db: Session) -> dict[str, int]:
    """Nhúng các món/quán active có nội dung mới hoặc đã đổi; commit một lần ở cuối.

    Món/quán bị xoá thì vector xoá theo (FK CASCADE); bị ẩn thì vector còn nhưng `tim` lọc bỏ.
    """
    model = _ten_model()
    da_co = vector_repo.list_tat_ca(db)
    vec_mon = {v.idMonAn: v for v in da_co if v.idMonAn}
    vec_quan = {v.idDiaDiem: v for v in da_co if v.idDiaDiem}

    mons = mon_an_repo.list_active(db)
    danh_muc = vector_repo.ten_danh_muc(db)
    nguyen_lieu = vector_repo.nguyen_lieu_theo_mon(db)
    so_thich = mon_an_repo.so_thich_of(db, [m.idMonAn for m in mons])
    che_do = vector_repo.che_do_an_theo_mon(db)
    mon_ban = vector_repo.mon_theo_quan(db)

    # (cột khoá, id, đoạn văn, vector cũ nếu có)
    can_nhung: list[tuple[str, uuid.UUID, str, VectorNoiDung | None]] = []
    khong_doi = 0

    def xet(cot: str, id_: uuid.UUID, van_ban: str, cu: VectorNoiDung | None) -> None:
        nonlocal khong_doi
        if cu is not None and cu.maBam == _ma_bam(van_ban) and cu.model == model:
            khong_doi += 1
        else:
            can_nhung.append((cot, id_, van_ban, cu))

    for m in mons:
        van_ban = van_ban_mon(
            m,
            danh_muc.get(m.idDanhMucMonAn),
            nguyen_lieu.get(m.idMonAn, []),
            [st.tenSoThich for st, _ in so_thich.get(m.idMonAn, [])],
            che_do.get(m.idMonAn, []),
        )
        xet("idMonAn", m.idMonAn, van_ban, vec_mon.get(m.idMonAn))
    for dd in vector_repo.list_quan_active(db):
        xet("idDiaDiem", dd.idDiaDiem, van_ban_quan(dd, mon_ban.get(dd.idDiaDiem, [])), vec_quan.get(dd.idDiaDiem))

    ket_qua = {"monAn": 0, "diaDiem": 0, "khongDoi": khong_doi}
    if not can_nhung:
        return ket_qua
    vectors = embedding_service.nhung([vb for _, _, vb, _ in can_nhung], embedding_service.TAI_LIEU, cho_quota=True)
    for (cot, id_, van_ban, cu), vec in zip(can_nhung, vectors):
        fields = {
            "noiDungNhung": van_ban,
            "maBam": _ma_bam(van_ban),
            "model": model,
            "vector": json.dumps([round(x, 6) for x in vec]),
        }
        if cu is None:
            vector_repo.create(db, **{cot: id_}, **fields)
        else:
            for k, v in fields.items():
                setattr(cu, k, v)
        ket_qua["monAn" if cot == "idMonAn" else "diaDiem"] += 1
    db.commit()
    logger.info("Cập nhật chỉ mục vector: %s", ket_qua)
    return ket_qua


def _xep_hang(cau_hoi_vec: list[float], rows: list, so_ket_qua: int, model: str) -> list[tuple]:
    # shortcut: quét và tính cosine cho mọi vector trong Python, ổn với vài nghìn món/quán;
    # dữ liệu lên hàng chục nghìn thì chuyển sang vector DB (pgvector, Qdrant...) có chỉ mục ANN
    diem = []
    for doi_tuong, vec in rows:
        if vec.model != model:
            continue
        do_giong = sum(a * b for a, b in zip(cau_hoi_vec, json.loads(vec.vector)))  # vector đã chuẩn hoá: = cosine
        if do_giong >= settings.RAG_NGUONG_GIONG:
            diem.append((doi_tuong, do_giong))
    diem.sort(key=lambda x: x[1], reverse=True)
    return diem[:so_ket_qua]


def tim(
    db: Session, cau_hoi: str, *, tim_mon: bool = True, tim_quan: bool = True, so_ket_qua: int = 5
) -> tuple[list[tuple[MonAn, float]], list[tuple[DiaDiem, float]]]:
    """Món và quán giống nghĩa câu hỏi nhất, kèm độ giống (0-1), đã lọc ngưỡng, giảm dần."""
    model = _ten_model()
    q = embedding_service.nhung([cau_hoi], embedding_service.CAU_HOI, timeout=settings.CHAT_TIMEOUT_GIAY)[0]
    mon = _xep_hang(q, vector_repo.mon_kem_vector(db), so_ket_qua, model) if tim_mon else []
    quan = _xep_hang(q, vector_repo.quan_kem_vector(db), so_ket_qua, model) if tim_quan else []
    return mon, quan
