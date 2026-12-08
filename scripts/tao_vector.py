"""Lập chỉ mục vector (RAG) cho món/quán active: chỉ nhúng phần mới hoặc đã đổi nội dung.

Chạy từ thư mục be/ (lần đầu sau khi `alembic upgrade head`, sau đó pipeline thu thập tự gọi):
  python -m scripts.tao_vector
"""
import json
import logging

from app.db.session import SessionLocal
from app.services import vector_service


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    with SessionLocal() as db:
        ket_qua = vector_service.cap_nhat_chi_muc(db)
    print(json.dumps(ket_qua, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
