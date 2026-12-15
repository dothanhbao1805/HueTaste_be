from uuid import UUID

from pydantic import BaseModel

from app.core.constants import TrangThaiNoiDung


class MonAnAdminOut(BaseModel):
    idMonAn: UUID
    tenMon: str
    hinhAnh: str | None
    tenDanhMuc: str | None
    trangThai: TrangThaiNoiDung


class NguonWeb(BaseModel):
    tieuDe: str
    url: str
    trichDan: str
    phuHop: bool = False


class XacMinhMonOut(BaseModel):
    tenMon: str
    trangThai: TrangThaiNoiDung
    hinhAnh: str | None = None
    wikipedia: str | None = None
    coQuan: bool = False
    nguonWeb: list[NguonWeb] = []
    soNguonDocLap: int = 0
    loi: list[str] = []


class DiaDiemAdminOut(BaseModel):
    idDiaDiem: UUID
    tenDiaDiem: str
    diaChi: str | None
    anhUrl: str | None
    trangThai: TrangThaiNoiDung
