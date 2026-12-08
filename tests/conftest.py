import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401  đăng ký bảng vào metadata
from app.core import security
from app.core.constants import VaiTro
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models.nguoi_dung import NguoiDung
from app.services import embedding_service, kiem_tra_anh_service


@pytest.fixture(autouse=True)
def anh_luon_tai_duoc(monkeypatch):
    """Pipeline tải thử mọi ảnh; test không được gọi mạng thật nên mặc định coi ảnh đều dùng được."""
    monkeypatch.setattr(kiem_tra_anh_service, "kiem_tra", lambda url: kiem_tra_anh_service.OK)


NHUNG_THAT = embedding_service.nhung  # giữ hàm thật trước khi fixture autouse thay bằng bản giả


def nhung_gia(van_ban: list[str], task_type: str, timeout=None, **kw) -> list[list[float]]:
    """Embedding giả, không gọi mạng: mỗi từ (chữ thường) cộng 1 vào một ô theo crc32 -> đoạn văn chung nhiều từ
    thì vector gần nhau. Đủ để kiểm tra xếp hạng, không mô phỏng nghĩa thật."""
    import zlib

    ket_qua = []
    for t in van_ban:
        v = [0.0] * 64
        for tu in t.lower().replace(",", " ").replace(".", " ").split():
            v[zlib.crc32(tu.encode()) % 64] += 1
        ket_qua.append(embedding_service.chuan_hoa(v))
    return ket_qua


@pytest.fixture(autouse=True)
def embedding_khong_goi_mang(monkeypatch):
    """Pipeline thu thập gọi lập chỉ mục vector sau mỗi lần chạy; test luôn dùng embedding giả."""
    monkeypatch.setattr(embedding_service, "nhung", nhung_gia)


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with Session() as session:
        yield session
    engine.dispose()


@pytest.fixture()
def client(db_session):
    def _override():
        yield db_session

    app.dependency_overrides[get_db] = _override
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture()
def admin_user(db_session):
    user = NguoiDung(
        email="admin@test.com",
        matKhauMaHoa=security.hash_password("adminpass123"),
        hoTen="Admin",
        vaiTro=VaiTro.ADMIN.value,
        trangThai="active",
    )
    db_session.add(user)
    db_session.commit()
    return user


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def user_token(client):
    r = client.post(
        "/api/v1/auth/register",
        json={"email": "user@test.com", "matKhau": "password123", "hoTen": "Nguyen Van A"},
    )
    assert r.status_code == 201
    return r.json()["accessToken"]
