"""Gọi Gemini Embedding: biến đoạn văn thành vector số để so độ giống về nghĩa.

taskType: RETRIEVAL_DOCUMENT khi nhúng dữ liệu món/quán, RETRIEVAL_QUERY khi nhúng câu hỏi người dùng
(model được huấn luyện để hai loại này khớp nhau).
"""
import logging
import math
import time

import httpx

from app.core.config import settings
from app.core.exceptions import ExternalServiceError

logger = logging.getLogger(__name__)

_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:batchEmbedContents"
_TOI_DA_MOI_LO = 50  # mỗi đoạn tính 1 request vào quota/phút của gói miễn phí -> lô nhỏ
_CHO_QUOTA_GIAY = 60
_SO_LAN_CHO = 5

TAI_LIEU = "RETRIEVAL_DOCUMENT"
CAU_HOI = "RETRIEVAL_QUERY"


def chuan_hoa(v: list[float]) -> list[float]:
    """Đưa vector về độ dài 1 (số chiều < 3072 thì Gemini không tự chuẩn hoá) -> cosine = tích vô hướng."""
    do_dai = math.sqrt(sum(x * x for x in v))
    return [x / do_dai for x in v] if do_dai else v


def nhung(
    van_ban: list[str], task_type: str, timeout: float | None = None, cho_quota: bool = False
) -> list[list[float]]:
    """Trả vector đã chuẩn hoá, đúng thứ tự `van_ban`. Lỗi -> ExternalServiceError.

    cho_quota=True (lập chỉ mục chạy nền): gặp HTTP 429 thì chờ 60s rồi gửi lại lô đó, tối đa 5 lần.
    Chatbot để False để người dùng không phải chờ.
    """
    if not settings.GEMINI_API_KEY:
        raise ExternalServiceError("Chưa cấu hình GEMINI_API_KEY", "GEMINI_NOT_CONFIGURED")
    model = settings.GEMINI_MODEL_EMBEDDING
    ket_qua: list[list[float]] = []
    for i in range(0, len(van_ban), _TOI_DA_MOI_LO):
        lo = van_ban[i : i + _TOI_DA_MOI_LO]
        body = {
            "requests": [
                {
                    "model": f"models/{model}",
                    "content": {"parts": [{"text": t}]},
                    "taskType": task_type,
                    "outputDimensionality": settings.EMBEDDING_SO_CHIEU,
                }
                for t in lo
            ]
        }
        for lan in range(_SO_LAN_CHO + 1):
            try:
                r = httpx.post(
                    _URL.format(model=model),
                    headers={"x-goog-api-key": settings.GEMINI_API_KEY},
                    json=body,
                    timeout=timeout or settings.HTTP_TIMEOUT_GIAY,
                )
            except httpx.HTTPError as e:
                raise ExternalServiceError(
                    f"Không gọi được Gemini Embedding ({type(e).__name__})", "EMBEDDING_LOI"
                ) from e
            if r.status_code != 429 or not cho_quota or lan == _SO_LAN_CHO:
                break
            logger.info("Embedding hết quota/phút, chờ %ss (lô %d)", _CHO_QUOTA_GIAY, i // _TOI_DA_MOI_LO + 1)
            time.sleep(_CHO_QUOTA_GIAY)
        if r.status_code != 200:
            logger.warning("Embedding HTTP %s: %s", r.status_code, r.text[:200])
            raise ExternalServiceError(f"Gemini Embedding lỗi HTTP {r.status_code}", "EMBEDDING_LOI")
        try:
            vectors = [e["values"] for e in r.json()["embeddings"]]
        except (KeyError, TypeError, ValueError) as e:
            raise ExternalServiceError("Gemini Embedding trả dữ liệu không hợp lệ", "EMBEDDING_LOI") from e
        if len(vectors) != len(lo):
            raise ExternalServiceError("Gemini Embedding trả thiếu vector", "EMBEDDING_LOI")
        ket_qua.extend(chuan_hoa(v) for v in vectors)
    return ket_qua
