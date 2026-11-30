# Image API

API xử lý ảnh: **đổi định dạng** và **xoá nền (background removal)**.

| Mục | Giá trị |
|-----|---------|
| Base path | `/api/image` |
| Tag (Swagger) | `image` |
| Auth | Không yêu cầu |
| CORS | Cho phép tất cả origin (`Access-Control-Allow-Origin: *`), expose header `Content-Disposition` |
| Swagger UI | `GET /docs` |
| OpenAPI JSON | `GET /openapi.json` |

> Khi deploy sau reverse proxy / `tailscale serve` có path prefix (vd `/tenmoi`),
> URL đầy đủ là `https://<host>/tenmoi/api/image/...`.

## Quy ước chung

- **Request** dùng `multipart/form-data` (vì có upload file).
- **Response thành công** là **dữ liệu nhị phân** (ảnh hoặc file zip) kèm header `Content-Disposition: attachment` để tải về — *không phải JSON*.
  Header luôn có 2 dạng tên file (RFC 6266): `filename="anh.png"` (ASCII, đã bỏ dấu) và `filename*=UTF-8''%E1%BA%A3nh.png` (tên thật).
  Client nên ưu tiên đọc `filename*`. Header này được expose qua CORS nên JS khác origin đọc được.
- **Giới hạn:** mỗi file ≤ `MAX_UPLOAD_MB` (mặc định **15 MB**), cả request ≤ `MAX_REQUEST_MB` (mặc định **100 MB**), ảnh ≤ **40 triệu pixel** (vd 8000×5000).
- **Xử lý nặng chạy trong threadpool** nên một request xoá nền lâu không làm đứng các request khác (HLS, `/health`…).
- **Response lỗi** luôn là JSON theo cùng một khuôn:

  ```json
  { "detail": "<mô tả lỗi>" }
  ```

  với HTTP status `4xx`/`5xx` tương ứng (chi tiết ở từng endpoint và mục [Bảng lỗi](#bảng-lỗi-chung)).

---

# 1) POST `/api/image/convert`

Đổi định dạng một ảnh sang `jpg | jpeg | png | webp | bmp | tiff`.

## Request

| | |
|---|---|
| Method | `POST` |
| Path | `/api/image/convert` |
| Content-Type | `multipart/form-data` |

### Form fields

| Field     | Kiểu    | Bắt buộc | Mặc định | Ràng buộc / Giá trị hợp lệ | Mô tả |
|-----------|---------|:--------:|:--------:|----------------------------|-------|
| `file`    | file    | ✅ | — | Là một ảnh hợp lệ (đọc được bằng Pillow) | Ảnh nguồn |
| `ext`     | string  | ✅ | — | `jpg`, `jpeg`, `png`, `webp`, `bmp`, `tiff` (không phân biệt hoa/thường: `PNG` cũng hợp lệ) | Định dạng đích |
| `quality` | integer | ❌ | `90` | `1`–`100`; ngoài khoảng → `422` | Chất lượng nén — **chỉ áp dụng cho `jpg/jpeg/webp`**, bỏ qua với định dạng khác |

### Hành vi

- Khi `ext` là `jpg/jpeg/bmp`: ảnh được chuyển sang **RGB**, vùng trong suốt được **làm phẳng trên nền trắng**. Muốn giữ trong suốt hãy dùng `png`, `webp` hoặc `tiff`.
- Ảnh được **xoay theo EXIF orientation** trước khi lưu (ảnh dọc chụp bằng điện thoại không bị thành ngang).
- Mode màu lạ (CMYK, 16-bit, palette…) được tự chuyển về RGB/RGBA phù hợp với định dạng đích.
- Tên file kết quả = `<tên gốc bỏ đuôi>.<ext>`, riêng `jpeg` xuất ra đuôi `.jpg`.

## Response `200 OK`

| Header | Giá trị |
|--------|---------|
| `Content-Type` | Theo `ext`: `image/jpeg` (jpg/jpeg), `image/png`, `image/webp`, `image/bmp`, `image/tiff` |
| `Content-Disposition` | `attachment; filename="<tên ASCII>.<ext>"; filename*=UTF-8''<tên thật>.<ext>` |

**Body:** dữ liệu ảnh (binary).

## Lỗi

| Status | `detail` | Khi nào |
|:------:|----------|---------|
| `400` | `Empty file` | Body `file` rỗng |
| `400` | `Invalid or unsupported image file` | `file` không phải ảnh đọc được |
| `400` | `Corrupted or truncated image file` | Ảnh hỏng / bị cắt cụt khi giải mã |
| `400` | `Image too large: <W>x<H> (max 40,000,000 pixels)` | Ảnh quá nhiều pixel |
| `400` | `Cannot save image as <ext>: <chi tiết>` | Pillow không ghi được ảnh sang định dạng đích |
| `413` | `File too large (max 15 MB)` / `Request too large (max 100 MB)` | Vượt giới hạn dung lượng |
| `422` | *(FastAPI validation)* | Thiếu field bắt buộc `file`/`ext`, `ext` không thuộc `ImageFormatEnum`, hoặc `quality` ngoài `[1,100]` |
| `500` | `Convert failed` | Lỗi không lường trước khi convert (chi tiết chỉ ghi vào log server) |

> `ext` được validate bằng enum `ImageFormatEnum` (xem `src/schemas/image.py`) nên giá trị lạ trả `422` — Swagger cũng hiện dropdown chọn sẵn.

## Ví dụ

**cURL:**

```bash
curl -X POST http://localhost:8000/api/image/convert \
  -F "file=@avatar.jpg" \
  -F "ext=webp" \
  -F "quality=85" \
  -o avatar.webp
```

**JavaScript (fetch):**

```js
const fd = new FormData();
fd.append("file", fileInput.files[0]);
fd.append("ext", "png");

const res = await fetch("/api/image/convert", { method: "POST", body: fd });
if (!res.ok) throw new Error((await res.json()).detail);
const blob = await res.blob();               // image/png
const url = URL.createObjectURL(blob);       // dùng cho <img> hoặc link tải
```

---

# 2) POST `/api/image/remove-bg`

Xoá nền **một hoặc nhiều ảnh** bằng AI (thư viện [`rembg`](https://github.com/danielgatis/rembg), model ONNX **U2Net**). Kết quả trả về **một file ZIP**, mỗi ảnh bên trong là **PNG nền trong suốt (RGBA)**.

## Request

| | |
|---|---|
| Method | `POST` |
| Path | `/api/image/remove-bg` |
| Content-Type | `multipart/form-data` |

### Query params

| Param  | Kiểu    | Bắt buộc | Mặc định | Mô tả |
|--------|---------|:--------:|:--------:|-------|
| `crop` | boolean | ❌ | `false` | `true` → cắt sát chủ thể (bỏ phần trong suốt thừa quanh 4 cạnh). Áp dụng cho **mọi** ảnh trong request. |

> FastAPI ép kiểu bool: `true/false`, `1/0`, `on/off`, `yes/no` đều hợp lệ (không phân biệt hoa/thường).

### Form fields (body)

Body gồm **N phần file** (mỗi phần một ảnh).

| Field   | Kiểu | Bắt buộc | Mặc định | Mô tả |
|---------|------|:--------:|:--------:|-------|
| `<key>` | file | ✅ (1–20) | — | Ảnh nguồn. **`key` là field name** và được dùng làm **tên file kết quả** (`<key>.png`). Gửi nhiều phần để xử lý hàng loạt (tối đa `MAX_UPLOAD_FILES`, mặc định 20). |

> Trên Swagger (`/docs`) chọn ảnh ở field `images` (có thể thêm nhiều ảnh) → kết quả `images.png`, `images_1.png`…

### Ngữ nghĩa `key` (quan trọng)

Trong `FormData`, `key` chính là **field name**:

```js
const fd = new FormData();
fd.append("avatar1", file1);   // -> avatar1.png trong zip
fd.append("user_42", file2);   // -> user_42.png trong zip
```

- Chỉ những phần **là file** mới được xử lý.
- **Key trùng nhau** được phép: file thứ hai cùng key sẽ đặt tên `<key>_1.png`, thứ ba `<key>_2.png`… để không đè trong zip.
- Ký tự không hợp lệ trong tên file (`/ \ : * ? " < > |`, ký tự điều khiển) được thay bằng `_`; key rỗng → `image`.

### Tham số chưa hỗ trợ

Endpoint này **luôn dùng model `u2net`** và **không** nhận `model` / `alpha_matting` (khác với hàm service nội bộ). Nếu cần, sẽ bổ sung sau dưới dạng field dùng chung cho cả batch.

## Response `200 OK`

| Header | Giá trị |
|--------|---------|
| `Content-Type` | `application/zip` |
| `Content-Disposition` | `attachment; filename="avatars-nobg.zip"; filename*=UTF-8''avatars-nobg.zip` |

**Body:** file ZIP (nén DEFLATE). Mỗi entry:

| | |
|---|---|
| Tên entry | `<key>.png` (dedupe `_1`, `_2`… nếu key trùng) |
| Định dạng | PNG, RGBA (có kênh alpha trong suốt) |
| Kích thước | Bằng ảnh gốc; nếu `crop=true` thì bằng bounding box của chủ thể |

> **Luôn trả zip** — kể cả khi chỉ gửi 1 ảnh (zip chứa đúng 1 file).
> Nếu `crop=true` mà ảnh **không còn pixel nào** sau khi xoá nền (toàn bộ là nền), ảnh giữ nguyên kích thước (không cắt).

## Lỗi

| Status | `detail` | Khi nào |
|:------:|----------|---------|
| `400` | `No files uploaded` | Không có phần nào là file |
| `400` | `Too many files. Maximum number of files is 20.` | Gửi quá `MAX_UPLOAD_FILES` file |
| `400` | `Empty file for key '<key>'` | Một phần file bị rỗng |
| `400` | `[<key>] <mô tả>` | Ảnh của `<key>` không hợp lệ (vd `Invalid or unsupported image file`, `Image too large…`) |
| `413` | `[<key>] File too large (max 15 MB)` | Một ảnh vượt giới hạn dung lượng |
| `500` | `[<key>] Remove background failed` | Lỗi không lường trước khi xoá nền (chi tiết chỉ ghi vào log server) |

## Ví dụ

**cURL — nhiều ảnh:**

```bash
curl -X POST http://localhost:8000/api/image/remove-bg \
  -F "avatar1=@a.jpg" \
  -F "avatar2=@b.jpg" \
  -o avatars-nobg.zip
```

**cURL — một ảnh, cắt sát chủ thể (`crop` ở query):**

```bash
curl -X POST "http://localhost:8000/api/image/remove-bg?crop=true" \
  -F "avatar=@avatar.jpg" \
  -o avatars-nobg.zip
```

**JavaScript (fetch) — gửi nhiều file + tuỳ chọn crop qua query:**

```js
const fd = new FormData();
files.forEach((f, i) => fd.append(`avatar${i + 1}`, f));  // key -> avatarN.png

const res = await fetch("/api/image/remove-bg?crop=true", { method: "POST", body: fd });
if (!res.ok) throw new Error((await res.json()).detail);
const zipBlob = await res.blob();            // application/zip
```

> Muốn hiển thị từng ảnh trong zip trên trình duyệt mà không cần thư viện, có thể giải nén bằng `DecompressionStream("deflate-raw")`.

## Ghi chú vận hành

- **Model:** lần chạy đầu `rembg` tự tải `u2net.onnx` (~176MB) về `$U2NET_HOME` (mặc định `~/.u2net`). Trong Docker model đã được **bake sẵn** nên request đầu không phải chờ.
- **Cache:** session của model được cache trong RAM (`lru_cache`) — không load lại mỗi request.
- **Bộ nhớ:** mỗi worker giữ một bản model (~200–300MB). Cân nhắc khi tăng số worker.
- **Xử lý tuần tự + threadpool:** các ảnh được xử lý lần lượt trong threadpool. Toàn server chỉ chạy `REMBG_CONCURRENCY` (mặc định **1**) lượt xoá nền cùng lúc; request khác xếp hàng nhưng không chặn event loop.

---

## Bảng lỗi chung

Mọi lỗi đều trả JSON `{ "detail": "<message>" }`.

| Status | Ý nghĩa |
|:------:|---------|
| `400` | Request hợp lệ về cú pháp nhưng dữ liệu sai (file rỗng, ảnh hỏng, ảnh quá lớn, không có file…) |
| `413` | File hoặc request vượt giới hạn dung lượng |
| `422` | Thiếu/không đúng kiểu field bắt buộc (validation của FastAPI) |
| `500` | Lỗi không lường trước phía server |

Ví dụ:

```json
{ "detail": "[avatar1] Invalid or unsupported image file" }
```

---

## Phụ lục — Cấu trúc code

Toàn bộ code trong `src/`, chia theo tầng: `api` (routers) và `service` (nghiệp vụ).

```
src/
├── main.py           # entrypoint: FastAPI app + giới hạn body + CORS + mount router + static
├── api/              # 1 file / domain
│   ├── __init__.py   # api_router, prefix="/api", gộp các router con
│   ├── common.py     # ERROR_RESPONSES, attachment_headers(), read_upload()
│   ├── image.py      # /api/image/...
│   ├── face.py       # /api/face/...
│   ├── hls.py        # /api/hls/...
│   └── agent.py      # /api/agent/...
├── service/          # 1 file / domain, dài quá thì thành package
│   ├── image.py      # convert_img(), remove_bg()
│   ├── face.py       # index_bucket(), search_bucket()
│   ├── hls.py
│   └── agent/        # RAG Studio: db, document, embedding, ingest, kb, retrieval, llm, chat, ...
├── schemas/
│   ├── common.py     # ErrorResponseModel (dùng chung mọi domain)
│   ├── image.py      # ImageFormatEnum, FileResultDto
│   ├── face.py       # FaceModelEnum, S3ConfigDto, IndexResultModel, ...
│   └── agent/        # type có prefix Agent: AgentKnowledgeBaseModel, ...
└── web/              # trang demo (templates + static)
```

> Server chỉ phục vụ API — giao diện nằm ở client Next.js riêng (`../client`).

> ⚠️ Không đặt tên thư mục là `types` — sẽ che module chuẩn `types` của Python (vì `src` nằm đầu `sys.path`) và làm hỏng app. Dùng `schemas`.

### Chạy local

Cách gọn (khuyên dùng):

```bash
python run.py
```

Tương đương lệnh đầy đủ:

```bash
uvicorn main:app --app-dir src --reload
```
