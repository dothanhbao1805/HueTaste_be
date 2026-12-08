# Chatbot (trợ lý ảo) `/api/v1/tro-chuyen`

Đáp ứng: Người dùng 2.12; Trợ lý ảo 3.1, 3.2, 3.3, 3.5, 3.6. Code: `tro_chuyen_service.py`, `tro_chuyen_repo.py`, `schemas/tro_chuyen.py`, `endpoints/tro_chuyen.py`, `gemini_service.chat`. Dùng bảng có sẵn `CuocTroChuyen`, `TinNhan` (không có migration).

## Nguyên tắc
- **Dùng Gemini function calling**, không tự phân loại ý định. Model `GEMINI_MODEL_CHAT` (mặc định `gemini-3.5-flash-lite`, liệt kê nhiều model cách nhau dấu phẩy để dự phòng; lỗi/timeout `CHAT_TIMEOUT_GIAY` chuyển ngay model kế, không sleep). Hết model → 502 `CHATBOT_KHONG_KHA_DUNG`.
- **Món/quán bắt buộc lấy từ DB, AI chỉ diễn đạt** (system prompt `SYSTEM_PROMPT`). Câu hỏi chung về ẩm thực Huế thì AI tự trả lời; ngoài chủ đề thì từ chối. Muốn đổi giọng điệu/luật thì sửa prompt này.
- `gemini_service.chat(system, contents, tools)` trả **parts thô**. Gemini 3.x gắn `thoughtSignature` vào part `functionCall`: `hoi_dap` nối nguyên parts đó vào `contents` rồi mới thêm `functionResponse`, nếu không API trả 400.

## Vòng lặp tool (`hoi_dap`)
Tối đa `MAX_VONG_TOOL`=3 vòng gọi tool; vòng cuối không đưa tool để buộc model trả text. Tool lạ hoặc tham số xấu trả `{"loi": ...}` cho model, không làm hỏng lượt. Kết quả tool là JSON rút gọn (id, tên, giá, địa chỉ, điểm, lý do).

| Tool | Làm gì |
|---|---|
| `goi_y_mon_an` (`nganSach`, `soThich`, `buaAn`, `soMon`, `soDiaDiem`) | Gọi `goi_y_service.goi_y`; `soThich` đi vào `ghiChu` (cùng bộ từ khoá "cay", "ít cay", "nước dùng"…), vị trí lấy từ request. Tạo `NguCanh` + `GoiY` như `POST /goi-y` |
| `tim_dia_diem` (`tuKhoa`, `ganToi`) | `dia_diem_service.search`: theo tên quán, gộp thêm quán bán món có tên đó; `ganToi` (bán kính 3 km) cần `viDo/kinhDo`, không có thì báo model nhờ người dùng bật định vị |
| `tim_mon_an` (`tuKhoa`, `nguyenLieu`) | `mon_an_service.search` |
| `tim_theo_y_nghia` (`cauHoi`, `loai` ∈ mon_an/dia_diem/tat_ca) | RAG: `vector_service.tim` – tìm theo ý nghĩa khi người dùng mô tả nhu cầu/cảm giác chứ không nêu tên món. Trả `doPhuHop` (%) và thẻ món/quán (không lưu `GoiY`) |
| `chi_tiet_mon_an` / `chi_tiet_dia_diem` (id hoặc tên) | `get_chi_tiet` |

## RAG (tìm theo ý nghĩa)

- Bảng `VectorNoiDung` (migration 0010): mỗi món/quán active có một dòng gồm `noiDungNhung` (đoạn văn mô tả, do `vector_service.van_ban_mon/van_ban_quan` ghép từ danh mục, nguyên liệu, hương vị, chế độ ăn, buổi, thời tiết, giá / món quán bán), `vector` (JSON, đã chuẩn hoá độ dài 1), `maBam` (sha256 nội dung), `model` (`GEMINI_MODEL_EMBEDDING:EMBEDDING_SO_CHIEU`).
- Lập chỉ mục: `vector_service.cap_nhat_chi_muc` chỉ nhúng món/quán mới hoặc đổi `maBam`/`model`. Gọi tự động cuối pipeline thu thập (`thu_thap_service._cap_nhat_vector_an_toan`, lỗi chỉ log) hoặc tay: `python -m scripts.tao_vector`.
- Tìm: nhúng câu hỏi (`RETRIEVAL_QUERY`), cosine = tích vô hướng với mọi vector cùng model (Python thuần, đủ cho vài nghìn dòng), lọc `>= RAG_NGUONG_GIONG`, lấy top-K; món/quán ẩn/unverified bị lọc lúc truy vấn.
- Embedding: `embedding_service.nhung` (Gemini `batchEmbedContents`). Test dùng embedding giả autouse trong `tests/conftest.py`.

## Lưu tin nhắn
- Người dùng: `nguoiGui="NGUOI_DUNG"`, `loaiNoiDung="text"`. Lưu và commit **trước** khi gọi Gemini nên Gemini lỗi thì tin vẫn còn, không lưu câu trả lời (text rỗng cũng coi là lỗi `CHATBOT_TRA_LOI_RONG`). Nếu tin text cuối của cuộc là chính câu hỏi này (chưa được trả lời, app đang "Thử lại") thì dùng lại tin đó, không lưu thêm.
- Trả lời: `nguoiGui="TRO_LY"`, `loaiNoiDung="text"`.
- Mỗi món/quán do `goi_y_mon_an` tạo là **một `TinNhan`** `loaiNoiDung="goi_y"`, `idGoiY` trỏ GoiY, `noiDung` = lý do. Kết quả tìm/chi tiết (không có GoiY) chỉ trả thẻ trong response, không lưu.
- Lịch sử gửi model: `SO_TIN_LICH_SU`=10 tin text gần nhất (gồm tin mới; bỏ tin `TRO_LY` đứng đầu vì Gemini cần lượt đầu là của người dùng).
- `tieuDe` = 50 ký tự đầu của câu hỏi đầu tiên.
- `ngayTao` do app gán (`datetime.now()`) vì MySQL TIMESTAMP chỉ chính xác tới giây; cùng một lượt trả lời thì xếp người dùng → trả lời → thẻ (món trước quán, theo `thuHang`).

## API
Xem bảng trong `05-api-guidelines.md`. Mọi API cần token và chỉ thao tác trên cuộc trò chuyện của chính mình (khác chủ → 404 như không tồn tại). Mỗi lượt POST mất ~2–8 giây (1 lượt model, +1 nếu có tool) nên app cần hiện loading.

`POST /tro-chuyen/{id}/tin-nhan` body `{"noiDung": "Trưa nay ăn gì cay cay?", "viDo": 16.46, "kinhDo": 107.59}` → 
```json
{
  "tinNhanNguoiDung": {"idTinNhan": "…", "nguoiGui": "NGUOI_DUNG", "loaiNoiDung": "text", "noiDung": "…", "ngayTao": "…"},
  "traLoi": {"idTinNhan": "…", "nguoiGui": "TRO_LY", "loaiNoiDung": "text", "noiDung": "Trời se lạnh, bạn thử bún bò Huế nhé…", "ngayTao": "…"},
  "monAn": [{"idGoiY": "…", "monAn": {MonAnOut}, "diemSo": 0.82, "lyDoGiaiThich": "Hợp bữa trưa · …"}],
  "diaDiem": [{"idGoiY": "…", "diaDiem": {DiaDiemOut}, "diemSo": 0.7, "lyDoGiaiThich": "Có Bún bò Huế · …"}]
}
```
`idGoiY` là `null` ở thẻ đến từ tìm kiếm/chi tiết. `GET /tro-chuyen/{id}/tin-nhan` trả `Page[TinNhanOut]` theo thứ tự thời gian (mặc định `size=50`); tin `goi_y` kèm `monAn` hoặc `diaDiem` và `diemSo` để app vẽ lại thẻ.

## Test
`tests/test_tro_chuyen.py`: mock `gemini_service.chat` bằng `monkeypatch` (kịch bản parts theo từng lần gọi), không gọi mạng. Chạy thử thật với Gemini chỉ làm thủ công để kiểm prompt.
