"""Chatbot (trợ lý ảo): Gemini function calling. Món/quán luôn lấy từ DB qua các tool, AI chỉ diễn đạt.

Luồng một lượt: lưu tin người dùng -> gửi ~10 tin text gần nhất + tool cho Gemini -> nếu model gọi tool thì chạy tool
rồi gửi lại functionResponse (tối đa MAX_VONG_TOOL vòng) -> lưu câu trả lời + mỗi thẻ gợi ý là một TinNhan `goi_y`.
"""
import logging
import uuid
from datetime import datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.constants import BUA_AN_VAT, Buoi
from app.core.exceptions import AppException, ExternalServiceError, NotFoundError
from app.models.cuoc_tro_chuyen import CuocTroChuyen
from app.models.goi_y import GoiY
from app.models.nguoi_dung import NguoiDung
from app.models.tin_nhan import TinNhan
from app.repositories import dia_diem_repo, mon_an_repo, tro_chuyen_repo
from app.schemas.common import Page
from app.schemas.goi_y import YeuCauGoiY
from app.schemas.mon_an import DiaDiemOut, MonAnOut
from app.schemas.tro_chuyen import (
    CuocTroChuyenOut,
    GuiTinNhan,
    TheDiaDiemOut,
    TheMonOut,
    TinNhanOut,
    TraLoiOut,
)
from app.services import dia_diem_service, gemini_service, goi_y_service, mon_an_service, vector_service

logger = logging.getLogger(__name__)

NGUOI_DUNG = "NGUOI_DUNG"
TRO_LY = "TRO_LY"
LOAI_TEXT = "text"
LOAI_GOI_Y = "goi_y"
SO_TIN_LICH_SU = 10
MAX_VONG_TOOL = 3
BAN_KINH_GAN_KM = 3.0
SO_KET_QUA_TOOL = 5

SYSTEM_PROMPT = """Bạn là trợ lý ảo của ứng dụng HueTaste, tư vấn ẩm thực và địa điểm ăn uống ở thành phố Huế. \
Trả lời bằng tiếng Việt, thân thiện, ngắn gọn (tối đa khoảng 5 câu), không dùng bảng.

QUY TẮC DỮ LIỆU (bắt buộc):
- Món ăn và quán ăn của ứng dụng CHỈ lấy từ kết quả các công cụ (tool). Khi người dùng cần gợi ý món, tìm quán, \
tìm món, hoặc xem chi tiết một món/quán thì PHẢI gọi tool tương ứng.
- Tuyệt đối không nêu tên quán, địa chỉ, giá, giờ mở cửa nào không có trong kết quả tool. Tool không có kết quả thì \
nói rõ ứng dụng chưa có dữ liệu đó, đừng tự bịa và đừng đề xuất món/quán khác khi chưa gọi tool kiểm tra.
- Khi tool đã trả món/quán thì ứng dụng tự hiện thẻ chi tiết: bạn chỉ cần dẫn dắt ngắn gọn và nêu vài món/quán nổi bật \
cùng lý do, không chép lại toàn bộ danh sách.
- Câu hỏi chung về ẩm thực Huế (lịch sử món, cách ăn, nguyên liệu, văn hóa) thì tự trả lời, không cần tool.
- Câu hỏi ngoài chủ đề ẩm thực và du lịch Huế thì từ chối lịch sự và mời người dùng hỏi về món ăn, quán ăn ở Huế.
- Muốn tìm quán gần người dùng mà tool báo chưa có vị trí thì nhờ họ bật định vị trên ứng dụng."""

_BUOI_HOP_LE = [b.value for b in Buoi] + [BUA_AN_VAT]

TOOLS: list[dict[str, Any]] = [
    {
        "name": "goi_y_mon_an",
        "description": (
            "Gợi ý món ăn (kèm quán bán) phù hợp ngữ cảnh người dùng: thời tiết, buổi trong ngày, sở thích, "
            "chế độ ăn, ngân sách. Dùng khi người dùng hỏi 'ăn gì', 'gợi ý món', 'món nào hợp'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "nganSach": {"type": "INTEGER", "description": "Ngân sách tối đa mỗi món/người, đơn vị VND"},
                "soThich": {
                    "type": "STRING",
                    "description": "Yêu cầu về vị/kiểu món, ví dụ: cay, ít cay, ngọt, nước dùng, thanh đạm, chay",
                },
                "buaAn": {"type": "STRING", "enum": _BUOI_HOP_LE, "description": "Buổi ăn nếu người dùng nói rõ"},
                "soMon": {"type": "INTEGER", "description": "Số món muốn gợi ý (1-5), mặc định 3"},
                "soDiaDiem": {"type": "INTEGER", "description": "Số quán kèm theo (0-5), mặc định 2"},
            },
        },
    },
    {
        "name": "tim_dia_diem",
        "description": (
            "Tìm quán ăn trong cơ sở dữ liệu: theo tên quán, theo tên món (quán nào bán món đó), "
            "hoặc quán gần vị trí người dùng."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "tuKhoa": {"type": "STRING", "description": "Tên quán hoặc tên món. Bỏ trống nếu chỉ tìm quán gần đây"},
                "ganToi": {"type": "BOOLEAN", "description": "true nếu người dùng muốn quán gần vị trí của họ"},
            },
        },
    },
    {
        "name": "tim_mon_an",
        "description": "Tìm món ăn trong cơ sở dữ liệu theo tên món hoặc theo nguyên liệu.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "tuKhoa": {"type": "STRING", "description": "Tên món ăn"},
                "nguyenLieu": {"type": "STRING", "description": "Nguyên liệu chính, ví dụ: tôm, thịt bò"},
            },
        },
    },
    {
        "name": "tim_theo_y_nghia",
        "description": (
            "Tìm món/quán theo Ý NGHĨA khi người dùng mô tả nhu cầu, cảm giác hay hoàn cảnh mà không nêu tên món, "
            "ví dụ 'món ấm bụng ngày mưa', 'đồ ăn nhẹ thanh mát', 'quán có món chay'. "
            "Nếu người dùng nêu đúng tên món/quán thì dùng tim_mon_an / tim_dia_diem."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "cauHoi": {"type": "STRING", "description": "Nhu cầu của người dùng, viết lại ngắn gọn rõ nghĩa"},
                "loai": {
                    "type": "STRING",
                    "enum": ["mon_an", "dia_diem", "tat_ca"],
                    "description": "Tìm món, quán hay cả hai (mặc định mon_an)",
                },
            },
            "required": ["cauHoi"],
        },
    },
    {
        "name": "chi_tiet_mon_an",
        "description": "Xem chi tiết một món: mô tả, giá, nguyên liệu, các quán bán. Ưu tiên truyền idMonAn từ kết quả trước.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "idMonAn": {"type": "STRING", "description": "id món lấy từ kết quả tool trước"},
                "tenMon": {"type": "STRING", "description": "Tên món nếu chưa có id"},
            },
        },
    },
    {
        "name": "chi_tiet_dia_diem",
        "description": "Xem chi tiết một quán: địa chỉ, giờ mở cửa, điện thoại, các món bán. Ưu tiên truyền idDiaDiem.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "idDiaDiem": {"type": "STRING", "description": "id quán lấy từ kết quả tool trước"},
                "tenDiaDiem": {"type": "STRING", "description": "Tên quán nếu chưa có id"},
            },
        },
    },
]


# ---------------------------------------------------------------- tool

def _gia(mon: MonAnOut) -> str | None:
    def vnd(n: int) -> str:
        return f"{n:,}".replace(",", ".") + "đ"

    tu, den = mon.giaThamKhaoTu, mon.giaThamKhaoDen
    if tu and den and tu != den:
        return f"{vnd(tu)}-{vnd(den)}"
    gia = tu or den
    return vnd(gia) if gia else None


def _mon_rut_gon(mon: MonAnOut, **them: Any) -> dict[str, Any]:
    d = {"idMonAn": str(mon.idMonAn), "tenMon": mon.tenMon, "gia": _gia(mon), "moTa": (mon.moTa or "")[:150]}
    return {k: v for k, v in (d | them).items() if v not in (None, "")}


def _quan_rut_gon(dd: DiaDiemOut, **them: Any) -> dict[str, Any]:
    d = {
        "idDiaDiem": str(dd.idDiaDiem),
        "tenDiaDiem": dd.tenDiaDiem,
        "diaChi": dd.diaChi,
        "diemTrungBinh": dd.diemTrungBinh,
        "khoangCachKm": dd.khoangCachKm,
    }
    return {k: v for k, v in (d | them).items() if v not in (None, "")}


def _gioi_han(v: Any, thap: int, cao: int, mac_dinh: int) -> int:
    try:
        return min(max(int(v), thap), cao)
    except (TypeError, ValueError):
        return mac_dinh


def _so_nguyen(v: Any) -> int | None:
    try:
        return int(float(v)) if v is not None else None
    except (TypeError, ValueError):
        return None


def _uuid(v: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(v))
    except ValueError:
        return None


class _PhienTool:
    """Thực thi tool trong một lượt chat và gom thẻ món/quán để trả về app (id đầu tiên thắng, giữ thứ tự)."""

    def __init__(self, db: Session, user: NguoiDung, vi_do: float | None, kinh_do: float | None):
        self.db, self.user, self.vi_do, self.kinh_do = db, user, vi_do, kinh_do
        self.the_mon: dict[uuid.UUID, TheMonOut] = {}
        self.the_quan: dict[uuid.UUID, TheDiaDiemOut] = {}

    def chay(self, ten: str, args: dict[str, Any]) -> dict[str, Any]:
        ham = getattr(self, f"_{ten}", None)
        if ham is None or ten not in {t["name"] for t in TOOLS}:
            return {"loi": f"Không có công cụ {ten}"}
        try:
            return ham(args or {})
        except AppException as e:
            return {"loi": e.message}
        except ValidationError:
            return {"loi": "Tham số không hợp lệ"}

    def _them_mon(self, mon: MonAnOut, **kw: Any) -> None:
        self.the_mon.setdefault(mon.idMonAn, TheMonOut(monAn=mon, **kw))

    def _them_quan(self, dd: DiaDiemOut, **kw: Any) -> None:
        self.the_quan.setdefault(dd.idDiaDiem, TheDiaDiemOut(diaDiem=dd, **kw))

    def _goi_y_mon_an(self, a: dict[str, Any]) -> dict[str, Any]:
        bua = a.get("buaAn")
        kq = goi_y_service.goi_y(
            self.db,
            self.user,
            YeuCauGoiY(
                viDo=self.vi_do,
                kinhDo=self.kinh_do,
                buaAn=bua if bua in _BUOI_HOP_LE else None,
                nganSach=_so_nguyen(a.get("nganSach")),
                ghiChu=(str(a["soThich"])[:500] if a.get("soThich") else None),
                soMon=_gioi_han(a.get("soMon"), 1, 5, 3),
                soDiaDiem=_gioi_han(a.get("soDiaDiem"), 0, 5, 2),
            ),
        )
        # thẻ gợi ý ghi đè thẻ tìm kiếm cùng món/quán vì có idGoiY để lưu
        for m in kq.monAn:
            self.the_mon[m.monAn.idMonAn] = TheMonOut(
                idGoiY=m.idGoiY, monAn=m.monAn, diemSo=m.diemSo, lyDoGiaiThich=m.lyDoGiaiThich
            )
        for q in kq.diaDiem:
            self.the_quan[q.diaDiem.idDiaDiem] = TheDiaDiemOut(
                idGoiY=q.idGoiY, diaDiem=q.diaDiem, diemSo=q.diemSo, lyDoGiaiThich=q.lyDoGiaiThich
            )
        return {
            "monAn": [
                _mon_rut_gon(m.monAn, hopVi=f"{round(m.diemSo * 100)}%", lyDo=m.lyDoGiaiThich) for m in kq.monAn
            ],
            "diaDiem": [
                _quan_rut_gon(
                    q.diaDiem,
                    lyDo=q.lyDoGiaiThich,
                    banMon=", ".join(m.tenMon for m in q.monLienQuan),
                )
                for q in kq.diaDiem
            ],
            "nguCanh": {
                "buoi": kq.nguCanh.buoiTrongNgay,
                "thoiTiet": kq.nguCanh.thoiTiet,
                "nhietDo": kq.nguCanh.nhietDo,
                "ngayRam": kq.nguCanh.laNgayRam,
            },
        }

    def _tim_dia_diem(self, a: dict[str, Any]) -> dict[str, Any]:
        tu_khoa = str(a.get("tuKhoa") or "").strip() or None
        gan_toi = bool(a.get("ganToi"))
        co_vi_tri = self.vi_do is not None and self.kinh_do is not None
        if (gan_toi or not tu_khoa) and not co_vi_tri:
            return {"loi": "Chưa có vị trí của người dùng. Hãy nhờ họ bật định vị trên ứng dụng rồi hỏi lại."}
        vi_do, kinh_do = (self.vi_do, self.kinh_do) if co_vi_tri else (None, None)
        ban_kinh = BAN_KINH_GAN_KM if gan_toi else settings.HUE_BAN_KINH_KM

        def tim(q: str | None, id_mon: uuid.UUID | None = None) -> list[DiaDiemOut]:
            return dia_diem_service.search(
                self.db, q=q, vi_do=vi_do, kinh_do=kinh_do, ban_kinh_km=ban_kinh, id_mon=id_mon, page=1,
                size=SO_KET_QUA_TOOL,
            ).items

        ket_qua = tim(tu_khoa)
        if tu_khoa:
            # từ khóa cũng có thể là tên món -> gộp thêm quán bán món đó (bỏ trùng, tối đa SO_KET_QUA_TOOL)
            rows, _ = mon_an_repo.search(
                self.db, q=tu_khoa, id_danh_muc=None, nguyen_lieu=[], sap_xep="ten", page=1, size=3
            )
            da_co = {dd.idDiaDiem for dd in ket_qua}
            for mon, _, _ in rows:
                for dd in tim(None, mon.idMonAn):
                    if dd.idDiaDiem not in da_co and len(ket_qua) < SO_KET_QUA_TOOL:
                        ket_qua.append(dd)
                        da_co.add(dd.idDiaDiem)
        for dd in ket_qua:
            self._them_quan(dd)
        if not ket_qua:
            return {"diaDiem": [], "ghiChu": "Không tìm thấy quán phù hợp trong dữ liệu của ứng dụng"}
        return {"diaDiem": [_quan_rut_gon(dd) for dd in ket_qua]}

    def _tim_mon_an(self, a: dict[str, Any]) -> dict[str, Any]:
        tu_khoa = str(a.get("tuKhoa") or "").strip() or None
        nguyen_lieu = str(a.get("nguyenLieu") or "").strip() or None
        if not tu_khoa and not nguyen_lieu:
            return {"loi": "Cần tên món hoặc nguyên liệu để tìm"}
        page = mon_an_service.search(
            self.db,
            q=tu_khoa,
            id_danh_muc=None,
            nguyen_lieu=[nguyen_lieu] if nguyen_lieu else [],
            sap_xep="ten",
            page=1,
            size=SO_KET_QUA_TOOL,
        )
        for m in page.items:
            self._them_mon(m)
        if not page.items:
            return {"monAn": [], "ghiChu": "Không tìm thấy món phù hợp trong dữ liệu của ứng dụng"}
        return {"monAn": [_mon_rut_gon(m) for m in page.items], "tong": page.total}

    def _tim_theo_y_nghia(self, a: dict[str, Any]) -> dict[str, Any]:
        cau_hoi = str(a.get("cauHoi") or "").strip()[:500]
        if not cau_hoi:
            return {"loi": "Cần mô tả nhu cầu để tìm"}
        loai = a.get("loai") if a.get("loai") in ("mon_an", "dia_diem", "tat_ca") else "mon_an"
        mon, quan = vector_service.tim(
            self.db, cau_hoi, tim_mon=loai != "dia_diem", tim_quan=loai != "mon_an", so_ket_qua=SO_KET_QUA_TOOL
        )
        ds_mon = [MonAnOut.model_validate(m) for m, _ in mon]
        ds_quan = [dia_diem_service.dia_diem_out(q) for q, _ in quan]
        for m in ds_mon:
            self._them_mon(m)
        for q in ds_quan:
            self._them_quan(q)
        if not ds_mon and not ds_quan:
            return {"monAn": [], "diaDiem": [], "ghiChu": "Không có món/quán nào đủ phù hợp trong dữ liệu của ứng dụng"}
        return {
            "monAn": [_mon_rut_gon(o, doPhuHop=f"{round(d * 100)}%") for o, (_, d) in zip(ds_mon, mon)],
            "diaDiem": [_quan_rut_gon(o, doPhuHop=f"{round(d * 100)}%") for o, (_, d) in zip(ds_quan, quan)],
        }

    def _chi_tiet_mon_an(self, a: dict[str, Any]) -> dict[str, Any]:
        id_mon = _uuid(a.get("idMonAn")) if a.get("idMonAn") else None
        if id_mon is None and a.get("tenMon"):
            rows, _ = mon_an_repo.search(
                self.db, q=str(a["tenMon"]), id_danh_muc=None, nguyen_lieu=[], sap_xep="ten", page=1, size=1
            )
            id_mon = rows[0][0].idMonAn if rows else None
        if id_mon is None:
            return {"loi": "Không tìm thấy món này trong dữ liệu của ứng dụng"}
        ct = mon_an_service.get_chi_tiet(self.db, id_mon, self.user)
        self._them_mon(MonAnOut.model_validate(ct.model_dump()))
        return _mon_rut_gon(
            ct,
            danhMuc=ct.danhMuc.tenDanhMuc if ct.danhMuc else None,
            nguyenLieu=[n.tenNguyenLieu for n in ct.nguyenLieu],
            huongVi=[t.tenSoThich for t in ct.soThich],
            cheDoAn=[c.tenCheDo for c in ct.cheDoAn],
            buoiPhuHop=ct.buoiPhuHop,
            quanBan=[
                _quan_rut_gon(q.diaDiem, giaBan=q.giaBan, dacTrung=q.laMonDacTrung or None) for q in ct.diaDiem[:5]
            ],
        )

    def _chi_tiet_dia_diem(self, a: dict[str, Any]) -> dict[str, Any]:
        id_dd = _uuid(a.get("idDiaDiem")) if a.get("idDiaDiem") else None
        if id_dd is None and a.get("tenDiaDiem"):
            ds = dia_diem_repo.search(self.db, q=str(a["tenDiaDiem"]), id_mon=None, bbox=None, gioi_han=1)
            id_dd = ds[0].idDiaDiem if ds else None
        if id_dd is None:
            return {"loi": "Không tìm thấy quán này trong dữ liệu của ứng dụng"}
        ct = dia_diem_service.get_chi_tiet(self.db, id_dd, self.user)
        self._them_quan(DiaDiemOut.model_validate(ct.model_dump()))
        return _quan_rut_gon(
            ct,
            soDienThoai=ct.soDienThoai,
            gioMoCua=ct.gioMoCua,
            mucGia=ct.mucGia,
            monBan=[
                {"tenMon": m.monAn.tenMon, "giaBan": m.giaBan, "dacTrung": m.laMonDacTrung or None}
                for m in ct.monAn[:8]
            ],
        )


# ---------------------------------------------------------------- hội thoại

def _contents_tu_lich_su(tin: list[TinNhan]) -> list[dict[str, Any]]:
    # Gemini yêu cầu lượt đầu là của người dùng
    while tin and tin[0].nguoiGui != NGUOI_DUNG:
        tin = tin[1:]
    return [
        {"role": "user" if t.nguoiGui == NGUOI_DUNG else "model", "parts": [{"text": t.noiDung}]} for t in tin
    ]


def _text_cua(parts: list[dict[str, Any]]) -> str:
    return "".join(p["text"] for p in parts if "text" in p and not p.get("thought")).strip()


def hoi_dap(contents: list[dict[str, Any]], phien: _PhienTool) -> str:
    """Vòng lặp tool: model gọi tool -> chạy -> gửi lại functionResponse. Vòng cuối không đưa tool để buộc trả text."""
    for vong in range(MAX_VONG_TOOL + 1):
        parts = gemini_service.chat(SYSTEM_PROMPT, contents, TOOLS if vong < MAX_VONG_TOOL else None)
        goi = [p["functionCall"] for p in parts if "functionCall" in p]
        if not goi or vong == MAX_VONG_TOOL:
            return _text_cua(parts)
        # giữ nguyên parts gốc của model (kèm thoughtSignature) rồi mới nối functionResponse
        contents.append({"role": "model", "parts": parts})
        contents.append(
            {
                "role": "user",
                "parts": [
                    {"functionResponse": {"name": g["name"], "response": phien.chay(g["name"], g.get("args") or {})}}
                    for g in goi
                ],
            }
        )
    return ""  # không tới được


def _tin_out(tn: TinNhan, gy: GoiY | None, db: Session) -> TinNhanOut:
    mon = dd = None
    if gy is not None:
        if gy.idMonAn and (m := mon_an_repo.get_by_id(db, gy.idMonAn)):
            mon = MonAnOut.model_validate(m)
        if gy.idDiaDiem and (q := dia_diem_repo.get_by_id(db, gy.idDiaDiem)):
            dd = dia_diem_service.dia_diem_out(q)
    return TinNhanOut(
        idTinNhan=tn.idTinNhan,
        nguoiGui=tn.nguoiGui,
        loaiNoiDung=tn.loaiNoiDung,
        noiDung=tn.noiDung,
        ngayTao=tn.ngayTao,
        idGoiY=tn.idGoiY,
        diemSo=float(gy.diemSo) if gy is not None and gy.diemSo is not None else None,
        monAn=mon,
        diaDiem=dd,
    )


def _cuoc_cua_toi(db: Session, user: NguoiDung, id_cuoc: uuid.UUID) -> CuocTroChuyen:
    cuoc = tro_chuyen_repo.get_cuoc(db, id_cuoc, user.idNguoiDung)
    if cuoc is None:
        raise NotFoundError("Không tìm thấy cuộc trò chuyện", "CUOC_TRO_CHUYEN_NOT_FOUND")
    return cuoc


def tao_cuoc(db: Session, user: NguoiDung) -> CuocTroChuyenOut:
    cuoc = tro_chuyen_repo.create_cuoc(db, idNguoiDung=user.idNguoiDung, ngayTao=datetime.now())
    db.commit()
    return CuocTroChuyenOut(idCuocTroChuyen=cuoc.idCuocTroChuyen, tieuDe=cuoc.tieuDe, ngayTao=cuoc.ngayTao)


def list_cuoc(db: Session, user: NguoiDung, page: int, size: int) -> Page[CuocTroChuyenOut]:
    items, total = tro_chuyen_repo.list_cuoc(db, user.idNguoiDung, page, size)
    return Page[CuocTroChuyenOut](
        items=[CuocTroChuyenOut(idCuocTroChuyen=c.idCuocTroChuyen, tieuDe=c.tieuDe, ngayTao=c.ngayTao) for c in items],
        total=total,
        page=page,
        size=size,
    )


def list_tin_nhan(db: Session, user: NguoiDung, id_cuoc: uuid.UUID, page: int, size: int) -> Page[TinNhanOut]:
    _cuoc_cua_toi(db, user, id_cuoc)
    rows, total = tro_chuyen_repo.list_tin_nhan(db, id_cuoc, page, size)
    return Page[TinNhanOut](items=[_tin_out(tn, gy, db) for tn, gy in rows], total=total, page=page, size=size)


def xoa_cuoc(db: Session, user: NguoiDung, id_cuoc: uuid.UUID) -> None:
    tro_chuyen_repo.delete_cuoc(db, _cuoc_cua_toi(db, user, id_cuoc))
    db.commit()


def gui_tin_nhan(db: Session, user: NguoiDung, id_cuoc: uuid.UUID, body: GuiTinNhan) -> TraLoiOut:
    cuoc = _cuoc_cua_toi(db, user, id_cuoc)
    noi_dung = body.noiDung.strip()
    if not noi_dung:
        raise AppException("NOI_DUNG_RONG", "Nội dung tin nhắn không được để trống", 400)

    if not cuoc.tieuDe:
        cuoc.tieuDe = noi_dung[:50]
    # tin cuối là chính câu hỏi này và chưa được trả lời: app đang "Thử lại" sau lỗi, không lưu thêm bản nữa
    cuoi = tro_chuyen_repo.lich_su_text(db, id_cuoc, 1)
    if cuoi and cuoi[0].nguoiGui == NGUOI_DUNG and cuoi[0].noiDung == noi_dung:
        tin_user = cuoi[0]
    else:
        tin_user = tro_chuyen_repo.create_tin_nhan(
            db, datetime.now(), idCuocTroChuyen=id_cuoc, nguoiGui=NGUOI_DUNG, noiDung=noi_dung, loaiNoiDung=LOAI_TEXT
        )
    db.commit()  # lưu tin người dùng trước: Gemini lỗi thì tin vẫn còn, chỉ không có câu trả lời

    contents = _contents_tu_lich_su(tro_chuyen_repo.lich_su_text(db, id_cuoc, SO_TIN_LICH_SU))
    phien = _PhienTool(db, user, body.viDo, body.kinhDo)
    tra_loi = hoi_dap(contents, phien)
    if not tra_loi:
        raise ExternalServiceError("Trợ lý ảo chưa trả lời được, bạn thử hỏi lại nhé", "CHATBOT_TRA_LOI_RONG")

    bay_gio = datetime.now()
    tin_tra_loi = tro_chuyen_repo.create_tin_nhan(
        db, bay_gio, idCuocTroChuyen=id_cuoc, nguoiGui=TRO_LY, noiDung=tra_loi, loaiNoiDung=LOAI_TEXT
    )
    # mỗi gợi ý (đã có bản ghi GoiY) là một tin riêng; kết quả tìm kiếm không có GoiY thì chỉ trả thẻ, không lưu
    for the in [*phien.the_mon.values(), *phien.the_quan.values()]:
        if the.idGoiY is None:
            continue
        tro_chuyen_repo.create_tin_nhan(
            db,
            bay_gio,
            idCuocTroChuyen=id_cuoc,
            idGoiY=the.idGoiY,
            nguoiGui=TRO_LY,
            noiDung=the.lyDoGiaiThich or "",
            loaiNoiDung=LOAI_GOI_Y,
        )
    db.commit()
    return TraLoiOut(
        tinNhanNguoiDung=_tin_out(tin_user, None, db),
        traLoi=_tin_out(tin_tra_loi, None, db),
        monAn=list(phien.the_mon.values()),
        diaDiem=list(phien.the_quan.values()),
    )
