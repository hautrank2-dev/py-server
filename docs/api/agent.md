# Agent API — Nimbus RAG Studio

Backend cho RAG Studio: **knowledge base** (kho tài liệu) → **chunk + vector** trong MongoDB → **agent** (LLM + system prompt + các kho được đọc) → **hội thoại** lưu lịch sử. Kèm endpoint **Lab** để học từng bước, và endpoint **ask** để tích hợp agent vào ứng dụng khác.

| Mục | Giá trị |
|-----|---------|
| Base path | `/api/agent` |
| Tag (Swagger) | `agent` |
| Database | MongoDB (`MONGODB_URI`, `MONGODB_DB` trong `py-server/.env`) |
| Auth | Không có. API key LLM nằm trong `.env`, **không** nhận từ client |
| Client | `../util4us`: console `/agent`, trang hỏi đáp `/qa` |
| Hướng dẫn học | [`docs/rag-guide.md`](../rag-guide.md) |

## Cấu hình (`py-server/.env`)

| Biến | Mặc định | Ý nghĩa |
|------|----------|---------|
| `MONGODB_URI` | *(trống → API trả 503)* | Atlas `mongodb+srv://…`, local `mongodb://localhost:27017`, hoặc `mongomock://` (RAM, mất khi restart) |
| `MONGODB_DB` | `ai4us_agent` | Tên database |
| `AGENT_VECTOR_SEARCH` | `local` | `local` (numpy, mọi MongoDB) hoặc `atlas` (`$vectorSearch`) |
| `AGENT_ATLAS_INDEX_PREFIX` | `chunks_` | Tên index Atlas: `chunks_bge_m3`, `chunks_e5_small` |
| `AGENT_STORAGE_DIR` | `storage/agent` | Nơi lưu file gốc (để xử lý lại) |
| `GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY` | | Key LLM, chỉ cần một. Ollama không cần key |
| `<PROVIDER>_MODEL`, `<PROVIDER>_BASE_URL` | | Ghi đè model / địa chỉ mặc định của từng provider |

## Dữ liệu (collections)

```
knowledge_bases  {name, description, embedding_model, chunk_size, chunk_overlap, revision, created_at, updated_at}
documents        {kb_id, filename, ext, size, content_hash, status, error, n_pages, n_chars, n_chunks,
                  embedding_model, chunk_size, chunk_overlap, processing_ms, storage_path, ...}
chunks           {kb_id, document_id, index, page, text, n_chars, embedding_model,
                  vectors: {bge_m3: [1024 số]} | {e5_small: [384 số]}}
agents           {name, description, color, provider, model, system_prompt, temperature,
                  knowledge_base_ids[], top_k, min_score, history_turns, suggestions[]}
conversations    {agent_id, title, n_messages, created_at, updated_at}
messages         {conversation_id, role, content, status: done|error|stopped, error,
                  meta: {provider, model, retrieval, prompt[], llm_ms, temperature}, created_at}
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
| GET | `/config` | Model embedding, provider LLM (`configured` = đã có key), trạng thái DB, system prompt mặc định, giới hạn upload |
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
| POST | `/agents/{id}/ask` | `{question, history?}` | `{answer, provider, model, sources, retrieval_ms, llm_ms}` |

| Field agent | Kiểu | Mặc định | |
|-------------|------|:--------:|---|
| `name` | string 1–80 | — | |
| `description` | string | `""` | |
| `color` | `sky`/`violet`/`emerald`/`amber`/`rose`/`slate` | `sky` | Màu avatar |
| `provider` | `groq`/`gemini`/`openrouter`/`ollama` | `groq` | |
| `model` | string | `""` | Rỗng = model mặc định của provider |
| `system_prompt` | string | — | `/config.default_system_prompt` là mẫu |
| `temperature` | 0–1.5 | `0.2` | |
| `knowledge_base_ids` | string[] | `[]` | Rỗng = chat thuần với LLM, không RAG |
| `top_k` | 1–20 | `5` | |
| `min_score` | -1–1 | `0` | |
| `history_turns` | 0–10 | `3` | Số cặp hỏi–đáp cũ gửi kèm |
| `suggestions` | string[] ≤ 6 | `[]` | Câu gợi ý ở trang QA |

**ask** là endpoint tích hợp: không lưu hội thoại, chờ câu trả lời đầy đủ rồi trả JSON. `400` nếu provider thiếu API key, `502` nếu LLM báo lỗi.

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
| POST | `/conversations/{id}/messages` | `{content}` | **Server-Sent Events** |

Gửi tin nhắn: lỗi cấu hình (thiếu API key, agent đã xoá) trả `400` JSON **trước khi lưu gì**. Còn lại là `text/event-stream`:

| Event | Data | |
|-------|------|---|
| `message` | `Message` | Câu hỏi đã lưu |
| `context` | `{provider, model, retrieval, prompt}` | Chunk đã chọn + **đúng prompt** gửi cho LLM |
| `delta` | `{text}` | Một đoạn câu trả lời |
| `error` | `{detail}` | LLM báo lỗi (sai key, rate limit, Ollama chưa chạy, model không có…) |
| `done` | `{message}` | Câu trả lời đã lưu (status `done` / `error`), `meta` có retrieval, prompt, `llm_ms` |

Client ngắt kết nối giữa chừng → phần đã viết được lưu với status `stopped`. Hội thoại chưa có tiêu đề lấy 60 ký tự đầu của câu hỏi đầu tiên. Lịch sử gửi kèm chỉ gồm các cặp hỏi → đáp đã `done`.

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
