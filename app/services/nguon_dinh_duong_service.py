"""Đọc số liệu dinh dưỡng công bố trong Recipe hoặc bảng thành phẩm của trang nguồn."""

import ipaddress
import json
import logging
import re
import socket
import time
import unicodedata
from collections.abc import Iterator
from decimal import ROUND_HALF_UP, Decimal
from html import unescape
from html.parser import HTMLParser
from typing import Any

import httpx

from app.core.han_thu_thap import timeout_ngoai

logger = logging.getLogger(__name__)
_GIOI_HAN_BYTE = 2 * 1024 * 1024
_TIMEOUT = 8.0
_MA_CHUYEN_HUONG = {301, 302, 303, 307, 308}
_SO = r"\d{1,7}(?:\.\d{1,6}|,\d{1,2})?"
_GRAM = r"(?:g|gram(?:s)?|gam)"
_KHOI_LUONG = rf"(?P<so>{_SO})\s*{_GRAM}"
_KHAU_PHAN = r"(?:serving|portion|bowl|piece|slice|khẩu phần|phần|bát|tô|chén|miếng|cái)"
_CO_SO = re.compile(
    rf"(?:(?:per|trên|mỗi)\s+)?{_KHOI_LUONG}(?:\s+{_KHAU_PHAN})?"
    rf"|(?:1\s+)?{_KHAU_PHAN}\s*\(\s*(?P<phan>{_SO})\s*{_GRAM}\s*\)",
    re.IGNORECASE,
)
_CHI_SO = (
    ("nangLuongKcal", "calories", r"(?:kcal|kilocalories?)", Decimal(900)),
    ("damG", "proteinContent", _GRAM, Decimal(100)),
    ("carbohydrateG", "carbohydrateContent", _GRAM, Decimal(100)),
    ("chatBeoG", "fatContent", _GRAM, Decimal(100)),
)
_TIEU_DE_BANG = re.compile(
    r"(?:bảng )?(?:thành phần|giá trị|thông tin) dinh dưỡng (?:trong|trên|cho) (.+?)(?: thành phẩm)?",
    re.IGNORECASE,
)
_KHOI_LUONG_THANH_PHAM = re.compile(
    rf"\b(?:mỗi|trong|trên|cho)\s+({_SO}\s*{_GRAM})\s+(?:thành phẩm|món đã chế biến)\b",
    re.IGNORECASE,
)
_TEN_CHI_SO_BANG = {
    "năng lượng": "calories", "calo": "calories", "calories": "calories", "energy": "calories",
    "chất đạm": "proteinContent", "đạm": "proteinContent", "protein": "proteinContent",
    "bột đường": "carbohydrateContent", "chất bột đường": "carbohydrateContent",
    "carbohydrate": "carbohydrateContent", "carbohydrat": "carbohydrateContent",
    "chất béo": "fatContent", "chất béo tổng cộng": "fatContent", "total fat": "fatContent", "fat": "fatContent",
}


def _ip_cong_khai(host: str) -> str | None:
    for _, _, _, _, (ip, _) in socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM):
        dia_chi = ipaddress.IPv4Address(ip)
        if dia_chi.is_global and not dia_chi.is_multicast and not dia_chi.is_reserved:
            return ip
    return None


def tai_trang(link: str) -> tuple[str, str] | None:
    """Tải HTML qua HTTPS. Mỗi chặng kết nối thẳng tới IP công khai đã kiểm tra."""
    han_chot = time.monotonic() + timeout_ngoai(_TIMEOUT)
    try:
        url = httpx.URL(link).copy_with(fragment=None)
        for _ in range(4):
            if url.scheme != "https" or not url.host or url.userinfo or url.port not in (None, 443):
                return None
            ip = _ip_cong_khai(url.raw_host.decode("ascii"))
            con_lai = han_chot - time.monotonic()
            if ip is None or con_lai <= 0:
                return None
            # Kết nối bằng IP để tránh phân giải DNS lần hai, vẫn xác minh TLS theo tên miền gốc.
            host = url.raw_host.decode("ascii")
            with httpx.Client(trust_env=False, timeout=con_lai) as client, client.stream(
                "GET",
                url.copy_with(host=ip),
                headers={"Host": host, "Accept-Encoding": "identity", "User-Agent": "HueTasteBot/1.0"},
                extensions={"sni_hostname": host},
            ) as r:
                if r.status_code in _MA_CHUYEN_HUONG and r.headers.get("location"):
                    url = url.join(r.headers["location"]).copy_with(fragment=None)
                    continue
                r.raise_for_status()
                mime = r.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                if r.status_code != 200 or mime not in {"text/html", "application/xhtml+xml"}:
                    return None
                if r.headers.get("content-encoding", "identity").lower() != "identity":
                    return None
                body = bytearray()
                for khoi in r.iter_raw():
                    if len(body) + len(khoi) > _GIOI_HAN_BYTE or time.monotonic() >= han_chot:
                        return None
                    body.extend(khoi)
                return str(url), body.decode(r.encoding or "utf-8", errors="replace")
    except (httpx.HTTPError, httpx.InvalidURL, OSError, ValueError, LookupError) as e:
        logger.debug("Không tải được trang nguồn dinh dưỡng (%s)", type(e).__name__)
    return None


class _DocJsonLd(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.dang_doc = False
        self.khoi: list[str] = []
        self.du_lieu: list[Any] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script" and dict(attrs).get("type") == "application/ld+json":
            self.dang_doc = True

    def handle_data(self, data: str) -> None:
        if self.dang_doc:
            self.khoi.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self.dang_doc:
            try:
                self.du_lieu.append(json.loads("".join(self.khoi)))
            except (ValueError, RecursionError):
                pass  # Trang có thể có những khối JSON-LD khác vẫn hợp lệ.
            self.khoi.clear()
            self.dang_doc = False


class _DocBang(HTMLParser):
    """Giữ tiêu đề, đoạn văn và các ô đơn trong bảng theo thứ tự xuất hiện."""

    def __init__(self) -> None:
        super().__init__()
        self.van_ban: list[tuple[str, str]] = []
        self.bang: list[tuple[int, list[list[str]]]] = []
        self._the: str | None = None
        self._mau: list[str] = []
        self._do_sau = 0
        self._bang_loi = False
        self._dong: list[str] = []
        self._cac_dong: list[list[str]] = []
        self._an: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._an:
            return
        if tag in {"script", "style", "template", "noscript"}:
            self._an = tag
            return
        if tag == "table":
            self._do_sau += 1
            self._bang_loi = self._do_sau > 1
            if self._do_sau == 1:
                self._cac_dong = []
        elif self._do_sau == 1 and tag == "tr":
            self._dong = []
        elif self._do_sau == 1 and tag in {"th", "td"}:
            if any(k in {"rowspan", "colspan"} and v != "1" for k, v in attrs):
                self._bang_loi = True
            self._the = tag
            self._mau.clear()
        elif self._do_sau == 0 and tag in {"h1", "h2", "h3", "p"}:
            self._the = tag
            self._mau.clear()

    def handle_data(self, data: str) -> None:
        if self._the and not self._an:
            self._mau.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self._an:
            if tag == self._an:
                self._an = None
            return
        if tag == self._the:
            noi_dung = " ".join("".join(self._mau).split())
            if tag in {"th", "td"}:
                self._dong.append(noi_dung)
            else:
                self.van_ban.append((tag, noi_dung))
            self._the = None
        elif tag == "tr" and self._do_sau == 1 and self._dong:
            self._cac_dong.append(self._dong)
            self._dong = []
        elif tag == "table" and self._do_sau:
            self._do_sau -= 1
            if self._do_sau == 0 and not self._bang_loi:
                self.bang.append((len(self.van_ban), self._cac_dong))


def _nut_json(goc: Any) -> Iterator[dict[str, Any]]:
    hang_cho = [goc]
    while hang_cho:
        nut = hang_cho.pop()
        if isinstance(nut, list):
            hang_cho.extend(reversed(nut))
        elif isinstance(nut, dict):
            yield nut
            hang_cho.extend(reversed(list(nut.values())))


def _la_kieu(nut: dict[str, Any], kieu: str) -> bool:
    loai = nut.get("@type")
    cac_kieu = loai if isinstance(loai, list) else [loai]
    return any(v in (kieu, f"https://schema.org/{kieu}", f"http://schema.org/{kieu}") for v in cac_kieu)


def _ten(ten: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFC", unescape(ten)).casefold()))


def _co_huong_dan(huong_dan: Any) -> bool:
    if isinstance(huong_dan, str):
        return bool(huong_dan.strip())
    return any(isinstance(nut.get("text"), str) and nut["text"].strip() for nut in _nut_json(huong_dan))


def _khoi_luong(co_so: str | None) -> Decimal | None:
    m = _CO_SO.fullmatch(co_so.strip()) if isinstance(co_so, str) else None
    return Decimal((m["so"] or m["phan"]).replace(",", ".")) if m else None


def _quy_doi(nut: dict[str, Any]) -> dict[str, Decimal]:
    gram = _khoi_luong(nut.get("servingSize"))
    if gram is None or gram <= 0:
        return {}
    ket_qua = {}
    for cot, khoa, don_vi, gioi_han in _CHI_SO:
        gia_tri = nut.get(khoa)
        if not isinstance(gia_tri, str):
            continue
        mau = re.fullmatch(rf"({_SO})\s*{don_vi}", gia_tri.strip(), re.IGNORECASE)
        if mau:
            tren_100g = Decimal(mau[1].replace(",", ".")) * 100 / gram
            if tren_100g <= gioi_han:
                ket_qua[cot] = tren_100g.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    return ket_qua


def _doc_cac_dong(dong: list[list[str]], co_so: str) -> dict[str, Decimal]:
    du_lieu = {"servingSize": co_so}
    for o in dong:
        if len(o) not in (2, 3):
            continue
        khoa = _TEN_CHI_SO_BANG.get(_ten(o[0].split("(", 1)[0]))
        if khoa is None:
            continue
        gia_tri = " ".join(o[1:])
        if khoa in du_lieu and du_lieu[khoa] != gia_tri:
            return {}
        du_lieu[khoa] = gia_tri
    return _quy_doi(du_lieu)


def _trich_bang(html: str, ten_can_tim: str) -> dict[str, Decimal]:
    parser = _DocBang()
    parser.feed(html)
    ten = {_ten(txt).split(" bao nhiêu calo", 1)[0] for tag, txt in parser.van_ban if tag == "h1"}
    if ten != {ten_can_tim}:
        return {}
    dau_muc = next((i for i, (tag, _) in enumerate(parser.van_ban) if tag == "h2"), len(parser.van_ban))
    gioi_thieu = [txt for tag, txt in parser.van_ban[:dau_muc] if tag == "p"]
    ket_qua = []
    for truoc, dong in parser.bang:
        van_ban = parser.van_ban[:truoc]
        muc = next((i for i in range(len(van_ban) - 1, -1, -1) if van_ban[i][0] == "h2"), None)
        if muc is None:
            continue
        tieu_de = van_ban[muc][1].strip().casefold()
        co_so = _TIEU_DE_BANG.fullmatch(tieu_de)
        if not co_so:
            continue
        cac_muc_con = [txt.casefold() for tag, txt in van_ban[muc + 1:] if tag == "h3"]
        if cac_muc_con and not cac_muc_con[-1].startswith("năng lượng và chất sinh năng lượng"):
            continue
        khoi_luong = _khoi_luong(co_so[1])
        # Tiêu đề "100 g" tự nó không phân biệt thực phẩm đã nấu và nguyên liệu.
        mo_ta = [*gioi_thieu, tieu_de, *(txt for tag, txt in van_ban[muc + 1:] if tag == "p")]
        can_thanh_pham = {_khoi_luong(m[1]) for txt in mo_ta for m in _KHOI_LUONG_THANH_PHAM.finditer(txt)}
        if khoi_luong is not None and khoi_luong in can_thanh_pham:
            if chi_so := _doc_cac_dong(dong, co_so[1]):
                ket_qua.append(chi_so)
    return ket_qua[0] if ket_qua and all(d == ket_qua[0] for d in ket_qua) else {}


def trich_xuat(html: str, ten_mon: str) -> dict[str, Decimal]:
    parser = _DocJsonLd()
    parser.feed(html)
    ten_can_tim = _ten(ten_mon)
    ket_qua = []
    for cong_thuc in _nut_json(parser.du_lieu):
        ten = cong_thuc.get("name")
        if not _la_kieu(cong_thuc, "Recipe") or not isinstance(ten, str) or _ten(ten) != ten_can_tim:
            continue
        if not ten_can_tim or not _co_huong_dan(cong_thuc.get("recipeInstructions")):
            continue
        dd = cong_thuc.get("nutrition")
        if isinstance(dd, dict) and ("@type" not in dd or _la_kieu(dd, "NutritionInformation")):
            if chi_so := _quy_doi(dd):
                ket_qua.append(chi_so)
    # Không chọn tuỳ ý nếu một trang công bố nhiều bản ghi cùng tên với số liệu khác nhau.
    if ket_qua and all(chi_so == ket_qua[0] for chi_so in ket_qua):
        return ket_qua[0]
    return _trich_bang(html, ten_can_tim) if ten_can_tim and not ket_qua else {}
