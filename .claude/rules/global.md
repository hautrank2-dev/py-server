# Quy tắc code — Global

Tổng hợp các quy ước áp dụng cho toàn bộ project (Python / FastAPI).

## 1. Style & đặt tên (PEP 8)

- `snake_case` cho hàm, biến, module/file: `convert_img`, `remove_bg`, `image.py`.
- `PascalCase` cho class: `ImageFormat`, `FileResult`.
- `UPPER_CASE` cho hằng số, đặt ở đầu file: `EXT_META`, `DEFAULT_MODEL`.
- Có **type hints** cho tham số và giá trị trả về.
- Có **docstring** cho module và hàm public.

## 1a. Không tách hàm chỉ gọi một lần

- Hàm private (`_ten_ham`) chỉ được gọi **đúng một chỗ** thì viết thẳng vào nơi gọi, không tách thành hàm riêng. Đọc code không phải nhảy qua lại giữa các hàm để theo một luồng xử lý.
  ```python
  # Không nên: _split_long chỉ được _split_pieces gọi, _split_pieces chỉ được chunk_text gọi
  def chunk_text(text, size, overlap):
      for joiner, piece in _split_pieces(text, size): ...

  # Nên: viết thẳng vòng lặp trong chunk_text, dùng comment để đánh dấu từng bước
  ```
- Dùng comment ngắn để chia các bước trong hàm dài, thay vì tách hàm chỉ để đặt tên.
- Chỉ tách hàm riêng khi:
  - được gọi từ **2 chỗ trở lên**;
  - là API public của module (gọi từ file khác, endpoint, hàm trong `__all__`);
  - được truyền đi như giá trị (callback, `key=`, hàm chạy trong thread/executor);
  - đệ quy.

## 2. Import

- **Import module, không import hàm lẻ** — để đọc code biết ngay hàm đến từ đâu:
  ```python
  from service import image as image_service
  image_service.remove_bg(...)      # rõ nguồn gốc
  ```
- Nhóm import thành 3 khối, cách nhau dòng trống: **stdlib → third-party → local**.
- **Không dùng** `from x import *`.

## 3. Kiến trúc thư mục

- **Toàn bộ code nằm trong `src/`** (giống frontend). Chạy với `--app-dir src`.
- Chia theo **tầng (layer)**: `api/` (router) → `service/` (nghiệp vụ) → `schemas/` (kiểu dữ liệu); `web/` chỉ giữ vài trang demo nhỏ, giao diện chính ở client Next.js `../util4us`.
- Chi tiết cách tách file/thư mục trong từng tầng, quy ước đặt tên schema: xem `.claude/rules/structure.md`.

## 4. Quy ước API

- **Mọi endpoint đều dưới prefix `/api`** (đặt một lần ở `api/__init__.py`), gộp router con theo domain → `/api/image/...`, `/api/video/...`.
- Tham số cấu hình đơn giản (bool, số) → **query param**; dữ liệu file/form → **body** (`multipart/form-data`).
- **Response file** dùng `StreamingResponse` + `headers=common.attachment_headers(filename)` (header `Content-Disposition` chỉ nhận latin-1 — **không** tự ghép f-string, tên tiếng Việt sẽ làm crash 500).
- **Việc nặng CPU** (Pillow, rembg…) trong endpoint `async def` phải gọi qua `await concurrency.run_in_threadpool(...)`; nếu không cả server bị đứng trong lúc xử lý.
- **Đọc upload** bằng `common.read_upload(...)` (chặn file rỗng / quá `MAX_UPLOAD_MB`).
- **Response lỗi** luôn là JSON `{ "detail": "<message>" }` với status phù hợp (`400` dữ liệu sai, `413` quá lớn, `422` validation, `500` lỗi server). Lỗi `500` chỉ trả message chung, chi tiết ghi bằng `logger.exception(...)`.
- Validate đầu vào bằng **type/schema** (Enum, `ge/le`…) để FastAPI tự trả `422` và hiện đúng trong Swagger.

## 5. Types / Schemas

- Kiểu dữ liệu đặt trong `src/schemas/` (Enum, Pydantic model, NamedTuple); kiểu dùng chung mọi domain (vd `ErrorResponseModel`) ở `src/schemas/common.py`.
- ⚠️ **KHÔNG đặt tên thư mục là `types`** — sẽ che module chuẩn `types` của Python (vì `src` nằm đầu `sys.path`) và làm hỏng app. Dùng `schemas`.
- **Mỗi type phải có suffix theo loại:** `Enum` (enum), `Model` (Pydantic model), `Dto` (dữ liệu truyền/trả về nội bộ), `Type` (kiểu khác). Ví dụ: `ImageFormatEnum`, `ErrorResponseModel`, `FileResultDto`.
- Domain tách thành package (vd `agent`) thì mọi type thêm **prefix tên domain**: `AgentKnowledgeBaseModel` — xem `structure.md`.
- Hàm service trả về kiểu có tên rõ ràng (vd `FileResultDto` thay cho tuple trần `(buf, str, str)`).

## 6. Môi trường & chạy

- **Chạy dev:** `python run.py` (bọc sẵn `uvicorn main:app --app-dir src --reload`).
- **Venv dùng Python 3.13.** Tránh 3.14 (nhiều thư viện chưa có wheel → phải biên dịch, cần compiler). Docker dùng 3.12.
- **`requirements.txt` tối giản và pin version** (`==`) — chỉ dependency trực tiếp project dùng, không `pip freeze` cả môi trường global. Push `main` là deploy nên không để bản mới tự nhảy vào.
- **Deploy bằng Docker** (`docker compose up -d --build`); container tự cô lập, không cần cài Python/thư viện trên server.
- CORS: cho phép tất cả origin (`allow_origins=["*"]`), không bật credentials, expose `Content-Disposition` cho FE khác origin.

## 7. Tài liệu & Git

- Mỗi domain có tài liệu API trong `docs/api/<domain>.md`; **cập nhật docs mỗi khi đổi API** (path, param, response, lỗi). Header/message trong docs phải khớp thực tế.
- Khi di chuyển/đổi tên file, dùng **`git mv`** để giữ lịch sử.
