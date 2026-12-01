# Agent API — Nimbus RAG Studio

Backend cho RAG Studio: **knowledge base** (kho tài liệu) → **chunk + vector** trong MongoDB → **agent** (LLM + system prompt + các kho được đọc + **data source** là database ngoài được truy vấn chỉ đọc) → **hội thoại** lưu lịch sử. Kèm endpoint **Lab** để học từng bước, và endpoint **ask** để tích hợp agent vào ứng dụng khác.

| Mục | Giá trị |
|-----|---------|
| Base path | `/api/agent` |
| Tag (Swagger) | `agent` |
| Database | MongoDB (`MONGODB_URI`, `MONGODB_DB` trong `py-server/.env`) |
| Auth | Không có. API key LLM nằm trong `.env`, **không** nhận từ client |
| Client | `../util4us`: console `/agent`, hỏi đáp `/agent/qa` |
| Hướng dẫn học | [`docs/rag-guide.md`](../rag-guide.md) |

## Cấu hình (`py-server/.env`)

| Biến | Mặc định | Ý nghĩa |
|------|----------|---------|
| `MONGODB_URI` | *(trống → API trả 503)* | Atlas `mongodb+srv://…`, local `mongodb://localhost:27017`, hoặc `mongomock://` (RAM, mất khi restart) |
| `MONGODB_DB` | `ai4us_agent` | Tên database |
| `AGENT_VECTOR_SEARCH` | `local` | `local` (numpy, mọi MongoDB) hoặc `atlas` (`$vectorSearch`) |
| `AGENT_ATLAS_INDEX_PREFIX` | `chunks_` | Tên index Atlas: `chunks_bge_m3`, `chunks_e5_small` |
| `AGENT_STORAGE_DIR` | `storage/agent` | Nơi lưu file gốc (để xử lý lại) |
| `ANTHROPIC_API_KEY`, `GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY` | | Key LLM, chỉ cần một. Ollama không cần key. Claude (`anthropic`) gọi qua SDK `anthropic`, các provider khác qua SDK `openai` |
| `<PROVIDER>_MODEL`, `<PROVIDER>_BASE_URL` | | Ghi đè model / địa chỉ mặc định của từng provider |
| `AGENT_URL`, `AGENT_MODEL` | | LLM local (Ollama): địa chỉ gốc của server (vd `http://localhost:11434`, tự thêm `/v1`) và model mặc định |
| `CUSTOM_API_KEY` | | Key cho LLM bên ngoài (provider `custom`) nếu server đó cần — key không bao giờ nhận từ client |
| `AGENT_DATA_SOURCES` | *(tắt)* | `1` = bật data source. Tắt thì mọi endpoint `/data-sources` trả `403` và agent bỏ qua data source đã gắn. Chỉ bật trên server không public: API không có đăng nhập, URI database lưu ở server |

## Dữ liệu (collections)

```
knowledge_bases  {name, description, embedding_model, chunk_size, chunk_overlap, revision, created_at, updated_at}
documents        {kb_id, filename, ext, size, content_hash, status, error, n_pages, n_chars, n_chunks,
                  embedding_model, chunk_size, chunk_overlap, processing_ms, storage_path, ...}
chunks           {kb_id, document_id, index, page, text, n_chars, embedding_model,
                  vectors: {bge_m3: [1024 số]} | {e5_small: [384 số]}}
agents           {name, description, color, provider, model, base_url, system_prompt, temperature,
                  knowledge_base_ids[], data_source_ids[], top_k, min_score, history_turns, suggestions[]}
data_sources     {name, description, type: mongodb|postgres|mysql, uri (có mật khẩu, không trả ra API),
                  database, all_tables, tables: [{name, description, hidden_fields[]}], row_limit, timeout_s,
                  table_schemas: [{name, fields: [{name, type}], n_rows}], inspected_at, ...}
conversations    {agent_id, title, n_messages, created_at, updated_at}
messages         {conversation_id, role, content, status: done|error|stopped, error,
                  meta: {provider, model, retrieval, tool_calls[], prompt[], llm_ms, temperature}, created_at}
```

- Index tạo tự động ở lần kết nối đầu (vd unique `(kb_id, content_hash)` để chặn upload trùng trong một kho).
- Vector nằm ở `vectors.<model>`: mỗi model một đường dẫn, vì Atlas Vector Search index cố định số chiều theo field.
- `revision` của kho tăng mỗi khi tập chunk đổi → cache vector (chế độ `local`) biết khi nào phải tải lại.

## Luồng xử lý

```
Upload (202, trả ngay) → lưu file gốc + document "queued"
   └─ worker nền (1 luồng): queued → processing → tách chữ → chia chunk → embedding → insert chunks → ready | error
Hỏi:  câu hỏi → embedding (theo model của từng kho) → top-k cosine (local: numpy / atlas: $vectorSearch)
      → prompt = system prompt + lịch sử + <context>[1]…[k]</context> + câu hỏi → LLM stream → lưu message
```

Server khởi động lại giữa chừng → tài liệu `processing`/`queued` được xếp hàng lại ở lần kết nối DB đầu tiên.

## Quy ước chung

- Body JSON (trừ upload: `multipart/form-data`). Id là chuỗi ObjectId 24 ký tự hex.
- Lỗi: JSON `{ "detail": "..." }` — `400` dữ liệu sai · `404` không tồn tại · `422` validation (detail là mảng) · `502` LLM báo lỗi (ask) · `503` chưa cấu hình / mất kết nối MongoDB.
- Mọi endpoint là `def` (threadpool) — embedding và pymongo không chặn event loop.

---

## Tổng quan

| Method | Path | Mô tả |
|--------|------|-------|
| GET | `/config` | Model embedding, provider LLM (`configured` = đã có key), trạng thái DB, system prompt mặc định, `prompt_presets` (mẫu prompt theo phòng ban: `{id, label, prompt}`), giới hạn upload |
| GET | `/llm-models?provider=&base_url=` | Model chat đang có: `ollama` / `custom` hỏi thẳng `GET <url>/models` (bỏ model embedding), cloud trả danh sách gợi ý. Trả `{provider, base_url, models[], error}` — lỗi kết nối nằm trong `error`, không trả 5xx |
| GET | `/overview` | Trạng thái DB + số lượng kho / tài liệu / chunk / agent / hội thoại / tin nhắn |

## Knowledge base

| Method | Path | Body | Trả về |
|--------|------|------|--------|
| GET | `/knowledge-bases` | | `KnowledgeBase[]` (kèm `n_documents`, `n_ready`, `n_chunks`) |
| POST | `/knowledge-bases` | `{name, description?, embedding_model?, chunk_size?, chunk_overlap?}` | `201 KnowledgeBase` |
| GET | `/knowledge-bases/{id}` | | `KnowledgeBase` |
| PATCH | `/knowledge-bases/{id}` | field muốn đổi | `{knowledge_base, reindexed}` |
| DELETE | `/knowledge-bases/{id}` | | `204` — xoá tài liệu, chunk, file gốc; gỡ khỏi agent |
| POST | `/knowledge-bases/{id}/search` | `{query, top_k?, min_score?}` | `Retrieval` — thử Retrieval, không gọi LLM |

`chunk_overlap` ≤ `chunk_size / 2`. PATCH đổi `embedding_model` / `chunk_size` / `chunk_overlap` → xoá mọi chunk của kho và xử lý lại toàn bộ tài liệu (`reindexed` = số tài liệu).

## Tài liệu

| Method | Path | Trả về |
|--------|------|--------|
| GET | `/knowledge-bases/{id}/documents` | `Document[]` mới nhất trước |
| POST | `/knowledge-bases/{id}/documents` | `202 {documents, skipped}` — field `files` lặp cho mỗi file |
| GET | `/documents/{id}/chunks` | `{document, chunks[]}` (không kèm vector) |
| POST | `/documents/{id}/reindex` | `202 Document` (status `queued`) |
| DELETE | `/documents/{id}` | `204` |

```bash
curl -F "files=@chinh-sach.pdf" -F "files=@ghi-chu.md" \
  http://localhost:8000/api/agent/knowledge-bases/<kb_id>/documents
```

File bị bỏ qua (kèm `reason`): đuôi không phải pdf/docx/xlsx/txt/md, rỗng, > 20MB, hoặc trùng nội dung với tài liệu đã có trong kho. Tối đa 20 file mỗi lần.

`Retrieval`:

```json
{
  "mode": "local",
  "models": ["minilm"],
  "n_chunks": 11,
  "embed_ms": 17.9,
  "search_ms": 0.4,
  "elapsed_ms": 24.4,
  "hits": [
    { "rank": 1, "kb_id": "…", "kb_name": "Chính sách HR", "document_id": "…",
      "filename": "chinh-sach-nghi-phep.txt", "chunk_id": "…", "chunk_index": 0,
      "page": null, "text": "… 14 ngày phép năm …", "score": 0.8861 }
  ]
}
```

## Agent

| Method | Path | Body | Trả về |
|--------|------|------|--------|
| GET | `/agents` | | `Agent[]` (kèm `n_conversations`) |
| POST | `/agents` | xem bảng dưới | `201 Agent` |
| GET | `/agents/{id}` | | `Agent` |
| PATCH | `/agents/{id}` | field muốn đổi | `Agent` |
| DELETE | `/agents/{id}` | | `204` — xoá cả hội thoại của agent |
| POST | `/agents/{id}/ask` | `{question, history?, provider?, model?}` | `{answer, provider, model, sources, tool_calls, retrieval_ms, llm_ms}` |

| Field agent | Kiểu | Mặc định | |
|-------------|------|:--------:|---|
| `name` | string 1–80 | — | |
| `description` | string | `""` | |
| `color` | `sky`/`violet`/`emerald`/`amber`/`rose`/`slate` | `sky` | Màu avatar |
| `provider` | `anthropic`/`groq`/`gemini`/`openrouter`/`ollama`/`custom` | `groq` | `anthropic` = Claude (không dùng `temperature`); `custom` = LLM bên ngoài tương thích OpenAI |
| `model` | string | `""` | Rỗng = model mặc định của provider; bắt buộc với `custom` |
| `base_url` | string ≤ 500 | `""` | Chỉ dùng với `custom` (bắt buộc, http/https). Chỉ có host thì tự thêm `/v1`. Provider khác luôn lưu `""` |
| `system_prompt` | string | — | `/config.default_system_prompt` hoặc một mục của `/config.prompt_presets` là mẫu |
| `temperature` | 0–1.5 | `0.2` | |
| `knowledge_base_ids` | string[] | `[]` | Rỗng = chat thuần với LLM, không RAG |
| `data_source_ids` | string[] ≤ 10 | `[]` | Database ngoài agent được truy vấn (xem [Data source](#data-source)) |
| `top_k` | 1–20 | `5` | |
| `min_score` | -1–1 | `0` | |
| `history_turns` | 0–10 | `3` | Số cặp hỏi–đáp cũ gửi kèm |
| `suggestions` | string[] ≤ 6 | `[]` | Câu gợi ý ở trang QA |

`provider` / `model` (tuỳ chọn) trong **ask** và khi gửi tin nhắn đổi LLM cho riêng câu hỏi đó — knowledge base, prompt và Retrieval vẫn của agent; bỏ trống = LLM của agent. `custom` chỉ dùng được URL đã lưu trên agent. `meta.provider` / `meta.model` của câu trả lời ghi model thực sự đã chạy.

**ask** là endpoint tích hợp: không lưu hội thoại, chờ câu trả lời đầy đủ rồi trả JSON. `400` nếu provider thiếu API key hoặc LLM bên ngoài thiếu URL / model, `502` nếu LLM báo lỗi.

```bash
curl -X POST http://localhost:8000/api/agent/agents/<agent_id>/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "Được nghỉ phép bao nhiêu ngày một năm?"}'
```

## Hội thoại

| Method | Path | Body | Trả về |
|--------|------|------|--------|
| GET | `/conversations?agent_id=&limit=50` | | `Conversation[]` mới cập nhật trước |
| POST | `/conversations` | `{agent_id, title?}` | `201 Conversation` |
| GET | `/conversations/{id}` | | `{conversation, messages[]}` |
| PATCH | `/conversations/{id}` | `{title}` | `Conversation` |
| DELETE | `/conversations/{id}` | | `204` |
| POST | `/conversations/{id}/messages` | `{content, provider?, model?}` | **Server-Sent Events** |

Gửi tin nhắn: lỗi cấu hình (thiếu API key, agent đã xoá) trả `400` JSON **trước khi lưu gì**. Còn lại là `text/event-stream`:

| Event | Data | |
|-------|------|---|
| `message` | `Message` | Câu hỏi đã lưu |
| `context` | `{provider, model, retrieval, prompt}` | Chunk đã chọn + **đúng prompt** gửi cho LLM |
| `delta` | `{text}` | Một đoạn câu trả lời |
| `tool_start` | `{tool, input}` | Agent bắt đầu truy vấn một data source |
| `tool_result` | `ToolCall` | Kết quả truy vấn (xem [Data source](#data-source)) |
| `error` | `{detail}` | LLM báo lỗi (sai key, rate limit, Ollama chưa chạy, model không có…) |
| `done` | `{message}` | Câu trả lời đã lưu (status `done` / `error`), `meta` có retrieval, prompt, `llm_ms` |

Client ngắt kết nối giữa chừng → phần đã viết được lưu với status `stopped`. Hội thoại chưa có tiêu đề lấy 60 ký tự đầu của câu hỏi đầu tiên. Lịch sử gửi kèm chỉ gồm các cặp hỏi → đáp đã `done`.

## Data source

Database ngoài (MongoDB, PostgreSQL, MySQL / MariaDB) mà agent được **truy vấn chỉ đọc** qua tool calling. Cần `AGENT_DATA_SOURCES=1`, nếu không mọi endpoint dưới đây trả `403`.

| Method | Path | Body | Trả về |
|--------|------|------|--------|
| GET | `/data-sources` | | `DataSource[]` (kèm `n_agents`) |
| POST | `/data-sources/probe` | `{type, uri?, source_id?, database?}` | `{database, databases[], tables[], elapsed_ms}` — kết nối thử. `uri` rỗng + `source_id` = dùng URI đã lưu |
| POST | `/data-sources` | xem bảng dưới + `uri` | `201 DataSource` — kết nối và đọc schema trước khi lưu |
| GET | `/data-sources/{id}` | | `DataSource` |
| PATCH | `/data-sources/{id}` | field muốn đổi (`uri` bỏ trống = giữ) | `DataSource` — đổi URI / database / bảng thì đọc lại schema |
| POST | `/data-sources/{id}/refresh-schema` | | `DataSource` |
| DELETE | `/data-sources/{id}` | | `204` — gỡ khỏi mọi agent; database ngoài không bị đụng tới |

| Field | Kiểu | Mặc định | |
|-------|------|:--------:|---|
| `name` | string 1–80 | — | |
| `description` | string ≤ 500 | `""` | Gửi cho LLM: database chứa gì |
| `type` | `mongodb`/`postgres`/`mysql` | — | URI phải khớp: `mongodb://`, `mongodb+srv://` · `postgres://`, `postgresql://` · `mysql://`, `mariadb://` |
| `uri` | string | — | Chỉ nhận vào, **không bao giờ trả ra**: API trả `uri_masked` (`user:****@host`) |
| `database` | string | `""` | Rỗng = database trong URI |
| `all_tables` | bool | `false` | Đọc **mọi** bảng / collection của database (tối đa 100). Bảng mới thêm sau chỉ được đọc khi refresh schema |
| `tables` | `[{name, description?, hidden_fields?[]}]` ≤ 200 | `[]` | Bảng / collection được đọc (bắt buộc ít nhất một khi `all_tables=false`). Với `all_tables`, chỉ cần liệt kê bảng muốn ghi mô tả / field ẩn. Postgres ngoài schema `public` ghi `schema.table` |
| `row_limit` | 1–500 | `50` | Số dòng tối đa mỗi truy vấn |
| `timeout_s` | 1–60 | `5` | Thời gian chạy tối đa mỗi truy vấn |

Trả thêm `table_schemas` (field + kiểu đọc từ database; SQL qua `information_schema`, MongoDB lấy mẫu 20 document), `inspected_at`, `n_agents`.

**Khi trả lời**, agent có data source được thêm vào cuối system prompt phần `## Databases` (mô tả + schema) và 1–2 tool:

| Tool | Input | Dùng cho |
|------|-------|----------|
| `query_sql` | `{source_id, sql}` | PostgreSQL / MySQL: một câu `SELECT` |
| `query_mongo` | `{source_id, collection, pipeline}` | MongoDB: aggregation pipeline; ObjectId viết `{"$oid": "…"}`, ngày viết `{"$date": "…"}` |

Lỗi (truy vấn sai, bị chặn) trả lại cho LLM tự sửa; tối đa 6 lượt gọi tool mỗi câu trả lời. Mỗi lần gọi thành một `ToolCall` trong `meta.tool_calls`:
`{id, tool, source_id, source_name, source_type, query, ok, error, columns[], rows[], truncated, elapsed_ms}`.

**Rào chắn** (ngoài tài khoản database chỉ đọc — lớp bảo vệ chắc nhất, nên dùng):

- SQL được phân tích bằng `sqlglot`: đúng một câu đọc; chặn INSERT / UPDATE / DELETE / DDL / `SELECT INTO` / `FOR UPDATE` / `SET` / `COPY` và hàm nguy hiểm (`pg_sleep`, `pg_read_file`, `dblink`, `LOAD_FILE`…); chỉ bảng được phép; server tự đặt `LIMIT`. Kết nối ở chế độ read-only (`default_transaction_read_only` / `SET SESSION TRANSACTION READ ONLY`) kèm statement timeout.
- MongoDB: chặn `$out`, `$merge`, `$where`, `$function`, `$accumulator`; `$lookup` / `$graphLookup` / `$unionWith` chỉ tới collection được phép; server tự thêm `$limit` và `maxTimeMS`.
- Field ẩn (`hidden_fields`, cộng mọi tên như `password`, `secret`, `token`, `api_key`, `salt`, `otp`): truy vấn nhắc tới (kể cả để lọc) bị từ chối, và bị xoá khỏi kết quả lẫn schema.
- Chuỗi dài hơn 500 ký tự bị cắt; kết quả gửi LLM tối đa 15.000 ký tự.

## Lab (không lưu gì)

| Method | Path | Body | |
|--------|------|------|---|
| POST | `/chunk-preview?chunk_size=&chunk_overlap=` | form `file` | Chia chunk thử một file |
| POST | `/embed` | `{texts[1..8], model?, kind?: query\|passage}` | Token, vector đầy đủ, ma trận cosine giữa mọi cặp |

## MongoDB Atlas Vector Search (tuỳ chọn)

1. `MONGODB_URI` trỏ tới Atlas (gói free M0 có Vector Search).
2. Chạy `.venv\Scripts\python scripts/create_atlas_vector_indexes.py` — tạo `chunks_bge_m3` (1024 chiều) và `chunks_e5_small` (384 chiều), similarity cosine, filter `kb_id`.
3. Đặt `AGENT_VECTOR_SEARCH=atlas`, restart. Atlas trả `vectorSearchScore = (1 + cos) / 2`; server đổi lại về cosine để cùng thang với chế độ `local`.

> Chế độ `atlas` chưa được chạy thử trên Atlas thật trong phiên phát triển này (máy dev không có Atlas). Chế độ `local` đã test end-to-end.
