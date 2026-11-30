# Face API

API tìm kiếm khuôn mặt: **index** ảnh trong một S3/MinIO bucket và **search** các ảnh chứa khuôn mặt của người trong ảnh mẫu.

| Mục | Giá trị |
|-----|---------|
| Base path | `/api/face` |
| Tag (Swagger) | `face` |
| Auth | Không yêu cầu (credentials bucket gửi kèm từng request) |
| CORS | Cho phép tất cả origin |
| Swagger UI | `GET /docs` |
| Client | Next.js app trong `../client` (server này chỉ phục vụ API) |

## Cách hoạt động

Pipeline: detect mặt (**SCRFD** — InsightFace) → embedding 512 chiều → so **cosine similarity**.

- **Index** (chậm, làm 1 lần): tải từng ảnh trong bucket về, detect mọi khuôn mặt, mỗi mặt tạo 1 vector. Embedding **cache theo ETag** trong `cache/` (gốc project), tách riêng theo `(endpoint, bucket, prefix, model)` — lần index sau chỉ xử lý ảnh mới/đã đổi.
- **Search** (nhanh): ảnh mẫu → 1 vector → so với toàn bộ vector đã index → trả JSON danh sách ảnh khớp kèm **presigned URL** (hết hạn 1 giờ) để xem/tải ảnh.

### Model embedding (`model`)

| Giá trị | Model | Nguồn | Ngưỡng gợi ý |
|---------|-------|-------|:---:|
| `insightface` *(mặc định)* | ArcFace buffalo_l (ONNX) | insightface | `0.4` |
| `adaface` | AdaFace IR-101 (WebFace12M) | Hugging Face [`minchul/cvlface_adaface_ir101_webface12m`](https://huggingface.co/minchul/cvlface_adaface_ir101_webface12m) | `0.3` |

> Embedding của 2 model **không so sánh chéo được** — search phải dùng đúng `model` đã index. Cache của mỗi model độc lập.

## Quy ước chung

- **Request** dùng `multipart/form-data`. **Credentials bucket đặt trong form body** (không đưa vào query string để không lọt vào log/URL); tuỳ chọn đơn giản (`secure`, `threshold`) là query param.
- **Response thành công** là **JSON** (không phải file).
- **Response lỗi** là JSON `{ "detail": "<mô tả lỗi>" }` với status `4xx`/`5xx`.

### Form fields cấu hình bucket (chung cho cả 2 endpoint)

| Field | Kiểu | Bắt buộc | Mặc định | Mô tả |
|-------|------|:--------:|:--------:|-------|
| `endpoint` | string | ✅ | — | S3/MinIO endpoint dạng `domain:port` (vd `minio.mydomain.com:9000`); scheme `http(s)://` nếu có sẽ bị bỏ |
| `access_key` | string | ✅ | — | Access key (username) |
| `secret_key` | string | ✅ | — | Secret key (password) |
| `bucket` | string | ✅ | — | Tên bucket |
| `prefix` | string | ❌ | `""` | Chỉ xử lý object dưới prefix này |
| `model` | string | ❌ | `insightface` | `insightface` \| `adaface` (enum `FaceModelEnum`) |

### Query params chung

| Param | Kiểu | Mặc định | Mô tả |
|-------|------|:--------:|-------|
| `secure` | boolean | `false` | `true` → kết nối bucket qua HTTPS |

---

# 1) POST `/api/face/index`

Index toàn bộ ảnh (`jpg/jpeg/png/bmp/webp`) trong bucket/prefix.

## Request

| | |
|---|---|
| Method | `POST` |
| Path | `/api/face/index` |
| Content-Type | `multipart/form-data` (chỉ gồm các form field cấu hình ở trên) |

## Response `200 OK`

```json
{
  "model": "insightface",
  "n_images": 100,
  "n_images_with_face": 87,
  "n_faces": 214
}
```

| Field | Mô tả |
|-------|-------|
| `n_images` | Tổng số ảnh đã quét trong bucket/prefix |
| `n_images_with_face` | Số ảnh có ít nhất 1 khuôn mặt |
| `n_faces` | Tổng số khuôn mặt đã index (1 ảnh nhiều người → nhiều mặt) |

## Lỗi

| Status | `detail` | Khi nào |
|:------:|----------|---------|
| `400` | `Cannot connect to bucket: <chi tiết>` | Sai endpoint/credentials/bucket, server không phản hồi |
| `400` | `Bucket has no image files (jpg/png/bmp/webp)` | Không có object nào là ảnh |
| `422` | *(FastAPI validation)* | Thiếu field bắt buộc, `model` không thuộc enum |
| `500` | `Index failed: <chi tiết>` | Lỗi không lường trước |

## Ví dụ

```bash
curl -X POST "http://localhost:8000/api/face/index?secure=false" \
  -F "endpoint=minio.mydomain.com:9000" \
  -F "access_key=admin" \
  -F "secret_key=secret123" \
  -F "bucket=photos" \
  -F "model=insightface"
```

---

# 2) POST `/api/face/search`

Tìm các ảnh trong bucket có khuôn mặt của người trong ảnh mẫu. **Bucket phải được index trước** với cùng cấu hình + model.

## Request

| | |
|---|---|
| Method | `POST` |
| Path | `/api/face/search` |
| Content-Type | `multipart/form-data` |

### Form fields

Các field cấu hình bucket ở trên, **cộng thêm**:

| Field | Kiểu | Bắt buộc | Mô tả |
|-------|------|:--------:|-------|
| `file` | file | ✅ | Ảnh mẫu chứa khuôn mặt cần tìm. Nếu ảnh có nhiều mặt, lấy **mặt có diện tích lớn nhất** |

### Query params

| Param | Kiểu | Mặc định | Ràng buộc | Mô tả |
|-------|------|:--------:|-----------|-------|
| `secure` | boolean | `false` | — | Như trên |
| `threshold` | float | `0.4` | `0.0`–`1.0` | Ngưỡng cosine similarity. Gợi ý: `insightface` ~0.4, `adaface` ~0.3. Thấp → nhiều kết quả, dễ nhầm; cao → chính xác, dễ sót |

## Response `200 OK`

Danh sách khớp **sắp xếp theo `score` giảm dần**:

```json
{
  "model": "insightface",
  "threshold": 0.4,
  "n_matches": 2,
  "matches": [
    { "object_name": "events/2026/img_012.jpg", "score": 0.8123, "url": "https://..." },
    { "object_name": "events/2026/img_045.jpg", "score": 0.5210, "url": "https://..." }
  ]
}
```

| Field | Mô tả |
|-------|-------|
| `object_name` | Key của ảnh trong bucket |
| `score` | Cosine similarity cao nhất giữa mặt cần tìm và các mặt trong ảnh (làm tròn 4 chữ số) |
| `url` | **Presigned GET URL** — xem/tải ảnh trực tiếp không cần credentials, **hết hạn sau 1 giờ** |

## Lỗi

| Status | `detail` | Khi nào |
|:------:|----------|---------|
| `400` | `Empty file` | Ảnh mẫu rỗng |
| `400` | `Invalid or unsupported image file` | Ảnh mẫu không decode được |
| `400` | `No face found in the sample image` | Không detect được mặt nào trong ảnh mẫu |
| `400` | `Bucket not indexed yet. ...` | Chưa gọi `/api/face/index` với cùng cấu hình + model |
| `422` | *(FastAPI validation)* | Thiếu field, `threshold` ngoài `[0,1]` |
| `500` | `Search failed: <chi tiết>` | Lỗi không lường trước |

## Ví dụ

```bash
curl -X POST "http://localhost:8000/api/face/search?threshold=0.4" \
  -F "file=@sample.jpg" \
  -F "endpoint=minio.mydomain.com:9000" \
  -F "access_key=admin" \
  -F "secret_key=secret123" \
  -F "bucket=photos" \
  -F "model=insightface"
```

**JavaScript (fetch):**

```js
const fd = new FormData();
fd.append("file", sampleFile);
fd.append("endpoint", "minio.mydomain.com:9000");
fd.append("access_key", "admin");
fd.append("secret_key", "secret123");
fd.append("bucket", "photos");
fd.append("model", "insightface");

const res = await fetch("/api/face/search?threshold=0.4", { method: "POST", body: fd });
if (!res.ok) throw new Error((await res.json()).detail);
const { matches } = await res.json();   // [{object_name, score, url}]
```

---

## Ghi chú vận hành

- **Model tải lần đầu:** `insightface` tự tải buffalo_l (~300MB) về `~/.insightface`; `adaface` tải repo (~360MB) về cache Hugging Face. Trong Docker cả hai đã **bake sẵn** vào image.
- **AdaFace load bằng `trust_remote_code`:** chạy code Python kèm repo [CVLFace](https://huggingface.co/minchul) (lab CVL, Michigan State University). Do code viết cho transformers 4.x, service khởi tạo class trực tiếp thay vì `AutoModel.from_pretrained` (xem `_get_adaface` trong `src/service/face.py`).
- **RAM:** mỗi worker giữ model trong RAM sau lần dùng đầu (buffalo_l ~300MB, AdaFace ~300MB). Cân nhắc khi tăng số worker.
- **Index đồng bộ:** request `/index` giữ kết nối đến khi xong (~0.3–1s/ảnh lần đầu). Bucket rất lớn nên chia theo `prefix`, hoặc nâng cấp sau thành background job.
- **Cache:** `cache/` ở gốc project chứa ảnh tải về + embedding (`index.json`). Xoá thư mục con tương ứng để buộc index lại từ đầu.
- **Riêng tư:** dữ liệu khuôn mặt là dữ liệu nhạy cảm — chỉ dùng với ảnh có quyền xử lý. Credentials không được lưu lại phía server.
