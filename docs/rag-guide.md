# Học RAG với Document Agent

Hướng dẫn đi kèm **Nimbus RAG Studio**: py-server `/api/agent` + MongoDB, client `util4us` với console `/agent` (knowledge base, agent, lab, hỏi đáp `/agent/qa`). Mục tiêu: hiểu **embedding** và **model** qua một hệ thống hỏi đáp tài liệu có cấu trúc như dự án thật, nhìn được từng bước thay vì một hộp đen.

- Tài liệu API chi tiết: [`docs/api/agent.md`](api/agent.md)
- Chạy model khác trên máy ảo: [Gemma 3 trên Linux VM và kết nối từ Windows](agent-gemma-linux-vm.md)
- Code: [Bản đồ code](#9-bản-đồ-code) ở cuối

---

## 1. RAG là gì, tại sao cần

LLM chỉ biết những gì có trong dữ liệu huấn luyện, nên không biết tài liệu riêng của bạn. Có hai cách để nó trả lời theo tài liệu:

| Cách | Làm gì | Khi nào hợp |
|------|--------|-------------|
| Nhồi cả tài liệu vào prompt | Dán toàn bộ văn bản vào câu hỏi | Tài liệu ngắn, ít câu hỏi |
| **RAG** | Chỉ đưa **vài đoạn liên quan nhất** vào prompt | Nhiều tài liệu, tài liệu dài, giới hạn token / chi phí / free tier |

RAG gồm 2 nửa:

1. **Retrieval**: tìm đoạn liên quan. Đây là chỗ **embedding** làm việc.
2. **Generation**: LLM đọc các đoạn đó và viết câu trả lời có trích nguồn. Đây là chỗ **model ngôn ngữ** làm việc.

```
Upload:  file → tách chữ → chia chunk → embedding → lưu vector          (1 lần / tài liệu)
Hỏi:     câu hỏi → embedding → so cosine → top-k chunk → prompt → LLM   (mỗi câu hỏi)
```

---

## 2. Chạy demo

**Server** (`py-server`, Python 3.13):

```bash
.venv\Scripts\python -m pip install -r requirements.txt
# py-server/.env: điền MONGODB_URI + 1 API key LLM (mục 3), xem .env.example
python run.py                 # http://localhost:8000/docs
```

`MONGODB_URI` có 3 lựa chọn:

| Giá trị | Khi nào |
|---------|---------|
| `mongodb+srv://…` (Atlas free M0) | Gần với dự án thật nhất, có cả Vector Search |
| `mongodb://localhost:27017` | MongoDB cài trên máy / Docker (`docker run -p 27017:27017 mongo`) |
| `mongomock://` | Chạy thử ngay không cài gì; dữ liệu nằm trong RAM, **mất khi restart server** |

**Client** (`util4us`):

```bash
pnpm install
pnpm dev                      # console: http://localhost:8082/agent · hỏi đáp: http://localhost:8082/agent/qa
```

Đi theo 4 bước ở trang Tổng quan: tạo knowledge base → upload tài liệu → tạo agent → hỏi ở `/agent/qa`.

Lần đầu dùng mỗi model embedding, server tự tải model từ Hugging Face về `~/.cache/huggingface` (minilm ~90MB, bge-base-en ~440MB). Các lần sau model nằm sẵn trên đĩa và trong RAM.

Không có API key LLM vẫn dùng được **Thử Retrieval** (trang chi tiết kho) và **Lab**, tức toàn bộ nửa Retrieval.

---

## 3. Lấy LLM free

Chỉ cần **một** trong các nhà cung cấp dưới. Điền key vào `py-server/.env` rồi restart server; ô "Nhà cung cấp" trên trang `/agent` sẽ hiện "đã có key".

| Provider | Lấy key | Model mặc định | Ghi chú |
|----------|---------|----------------|---------|
| **Groq** | https://console.groq.com/keys | `openai/gpt-oss-120b` | Rất nhanh, không cần thẻ. Giới hạn token/phút thấp: giữ `top_k` ≤ 5 |
| **Gemini** | https://aistudio.google.com/apikey | `gemini-flash-latest` | Tiếng Việt tốt. **Gói free dùng dữ liệu để cải thiện sản phẩm của Google** → đừng upload tài liệu nhạy cảm |
| **OpenRouter** | https://openrouter.ai/keys | `openrouter/free` | Một key dùng nhiều model `:free`; khoảng 50 request/ngày nếu chưa nạp tiền |
| **Ollama** | https://ollama.com/download | `qwen2.5:3b` | Chạy trên máy, riêng tư, không giới hạn. Không cần key |

Ollama: cài xong chạy `ollama pull qwen2.5:3b`. Card 4GB VRAM (như GTX 1650 Ti) chỉ chạy mượt model 2–4B; có thể thử `qwen3.5:2b`, `gemma4:e4b` rồi điền tên vào ô "Model LLM". Tên tag có thể đổi, kiểm tra ở https://ollama.com/library.

> Hạn mức free tier và danh sách model free thay đổi thường xuyên. Gặp lỗi `429` / `model not found` thì xem trang console của nhà cung cấp, đổi model, hoặc đổi provider.

---

## 4. Khái niệm, gắn với chỗ xem trên UI

**Embedding**: hàm biến một đoạn chữ thành vector số (384 chiều với minilm, 768 với bge-base-en). Model được huấn luyện để câu **gần nghĩa** cho vector **gần nhau**. Demo dùng 2 model tiếng Anh nên tài liệu và câu hỏi nên bằng tiếng Anh. → *Lab › Embedding*: heatmap mỗi ô là một chiều.

**Cosine similarity**: độ "cùng hướng" của 2 vector, từ -1 đến 1. Vì server chuẩn hoá mọi vector về độ dài 1 (`‖v‖ = 1`), cosine chỉ còn là tích vô hướng `a·b = Σ aᵢbᵢ`. Đó là lý do search chỉ cần một phép nhân ma trận `E @ q`. → *Lab › Embedding*: ma trận cosine.

**Token**: model không đọc chữ mà đọc token (mảnh từ). `▁` đánh dấu đầu một từ. Tiếng Việt thường bị cắt nhiều mảnh hơn tiếng Anh. Model có giới hạn số token (ở đây là 512), phần dư bị bỏ khi embedding. → *Lab › Embedding*: các chip token.

**Embedding đối xứng / bất đối xứng**: bge-base-en thêm instruction `Represent this sentence for searching relevant passages: ` trước **câu hỏi**, tài liệu giữ nguyên (bất đối xứng). minilm đối xứng: không tiền tố. → *Lab › Embedding*: nút `query` / `passage`.

**Chunking**: tài liệu dài phải cắt nhỏ vì (1) model embedding có giới hạn token, (2) một vector cho cả tài liệu dài sẽ "nhoè" nghĩa, (3) prompt chỉ chứa được vài đoạn. → *Lab › Chunking* và nút 👁 ở danh sách tài liệu của kho.

| Tham số | Nhỏ | Lớn |
|---------|-----|-----|
| `chunk_size` | Tìm trúng hơn nhưng mỗi chunk thiếu ngữ cảnh | Đủ ngữ cảnh nhưng vector nhoè, tốn token |
| `chunk_overlap` | Ý nằm ở ranh giới dễ bị cắt đôi | Lặp nội dung, nhiều chunk hơn |

**top_k / min_score**: lấy k chunk điểm cao nhất; `min_score` bỏ chunk quá xa. **Thang điểm mỗi model mỗi khác** (xem mục 5), nên `min_score` phải chỉnh theo model.

**Temperature**: độ ngẫu nhiên khi LLM chọn chữ. RAG nên để thấp (0–0.3) để bám tài liệu.

**Prompt grounding**: system prompt bắt LLM *chỉ* dùng `<context>`, trích `[n]` và nói "tài liệu không có" khi thiếu thông tin. → *Trang QA*: nút "Prompt" dưới mỗi câu trả lời; sửa prompt ở trang cấu hình agent.

**Unicode NFC**: chữ "ệ" có thể là 1 ký tự (NFC) hoặc "e" + 2 dấu tổ hợp (NFD). PDF hay ra NFD. Không chuẩn hoá thì cùng một từ bị tách token khác nhau. Server chuẩn hoá NFC khi tách chữ.

---

## 5. Số đo thật trên máy dev (i7-10750H, CPU only)

Embedding Lab với 2 model hiện tại (cosine với câu "Employees get 14 days of paid leave per year."):

| Câu | minilm | bge-base-en |
|---|:---:|:---:|
| "How many vacation days do I have each year?" | 0.52 | 0.65 |
| "The price of gold rose sharply today." | -0.01 | 0.33 |

Thang điểm mỗi model mỗi khác: minilm dàn rộng, bge-base-en dồn lên cao hơn — thứ Retrieval dùng là **thứ hạng**.

> Số đo dưới đây là của 2 model đa ngôn ngữ dùng trước đây (e5-small, bge-m3), giữ lại để tham khảo.

Đo với 4 tài liệu mẫu, tổng 11 chunk (`chunk_size` 300):

| | e5-small | bge-m3 |
|---|---|---|
| Lần đầu (tải model + embedding mọi chunk) | ~47 s (upload) | ~73 s (search đầu tiên) |
| Embedding 1 câu hỏi khi đã load | ~18 ms | ~130 ms |
| Phân bố cosine khi hỏi "Được nghỉ phép bao nhiêu ngày một năm?" | 0.72 → 0.89 | 0.35 → 0.72 |
| Câu đúng xếp hạng 1? | ✅ | ✅ |

Embedding Lab với bge-m3:

| Cặp câu | Cosine |
|---------|:------:|
| "Nhân viên được nghỉ phép 14 ngày mỗi năm." ↔ "Employees get 14 days of paid leave per year." | **0.903** |
| … ↔ "Mỗi năm tôi có bao nhiêu ngày phép?" | 0.756 |
| … ↔ "Giá vàng hôm nay tăng mạnh." | 0.409 |

Bài học: **điểm tuyệt đối không so được giữa các model** (e5 dồn mọi thứ về 0.7–0.9); thứ Retrieval dùng là **thứ hạng**. Câu Việt–Anh cùng nghĩa gần nhau hơn câu cùng tiếng Việt nhưng khác nghĩa.

---

## 6. Bài thử nên làm

**Lab › Embedding**
1. Cùng ý, khác ngôn ngữ (Việt / Anh), xem cosine.
2. Phủ định: "Được hút thuốc trong văn phòng" và "Không được hút thuốc trong văn phòng". Embedding thường cho 2 câu này **rất gần nhau**, đây là điểm yếu kinh điển.
3. Sai chính tả, viết không dấu ("nghi phep bao nhieu ngay"): điểm giảm bao nhiêu?
4. Với bge-base-en: đổi `query` ↔ `passage`, xem vector và điểm thay đổi.

**Lab › Chunking**
5. Cùng một file: `chunk_size` 200 rồi 2000. Đếm số chunk, đọc xem chunk nhỏ có còn hiểu được khi đứng một mình không.
6. `chunk_overlap` = 0 rồi hỏi một câu mà đáp án nằm đúng chỗ giao 2 chunk.

**Thử Retrieval** (cuối trang chi tiết kho)
7. Cùng câu hỏi, đổi model của kho `bge-base-en` ↔ `minilm` (kho tự xử lý lại): thứ hạng có đổi không?
8. Hỏi bằng từ đồng nghĩa không xuất hiện trong tài liệu ("phép năm" và "ngày nghỉ có lương"). Đây là lợi thế so với tìm theo từ khoá.
9. Hỏi một mã số / tên riêng hiếm (vd số hợp đồng). Embedding thường **kém** với chuỗi chính xác; đây là lý do người ta thêm BM25 (mục 8).

**Trang QA** (tạo vài agent cùng đọc một kho, khác model / prompt để so sánh)
10. Hỏi điều tài liệu **không có**: model có nói "không có" hay bịa?
11. "Tóm tắt toàn bộ tài liệu": thấy giới hạn của top-k.
12. Agent `top_k` = 1 so với 10; `temperature` 0 so với 1.2.
13. Đặt `min_score` thật cao để lọc hết chunk: LLM nhận context rỗng thì phản ứng ra sao?
14. Hỏi nối tiếp ("còn làm từ xa thì sao?"): history giúp LLM hiểu, nhưng **Retrieval chỉ dùng câu hỏi mới** → có khi tìm sai chunk. Hướng sửa ở mục 8.
15. So sánh provider: 3 agent dùng chung kho với Groq, Gemini, Ollama. Mở "Prompt" để chắc chắn cả 3 nhận cùng một context.
16. Agent không gắn kho nào (chat thuần) so với agent có kho: cùng câu hỏi về tài liệu, khác nhau thế nào?
17. Sửa system prompt, bỏ dòng "Never invent facts": model có bắt đầu bịa không?

---

## 7. Kiến trúc "dự án thật" trong demo

| Vấn đề thật | Cách demo giải quyết | Xem ở |
|-------------|----------------------|-------|
| Dữ liệu phải bền, nhiều người dùng chung | MongoDB: 6 collection, index tạo tự động, unique `(kb_id, content_hash)` chặn upload trùng | `service/agent/db.py` |
| Embedding file lớn rất lâu, không thể bắt request chờ | Upload trả `202` ngay; worker nền xử lý `queued → processing → ready/error`; client hỏi lại định kỳ | `service/agent/ingestion/pipeline.py`, trang chi tiết kho |
| Server restart giữa chừng | Lần kết nối DB đầu, tài liệu dang dở được xếp hàng lại | `requeue_pending` |
| Đổi model / cách chia chunk | Giữ file gốc trên đĩa → xoá chunk cũ, xử lý lại từ file | PATCH kho, nút ⟳ |
| Search nhanh mà không đọc DB mỗi lần | Cache ma trận vector theo `revision` của kho (tăng khi chunk đổi) | `service/agent/rag/retrieval.py` |
| Scale lên nhiều chunk | Đổi sang `$vectorSearch` của Atlas (index HNSW) bằng 1 biến môi trường | `AGENT_VECTOR_SEARCH=atlas` |
| Nhiều trợ lý, nhiều cấu hình | Agent tách khỏi dữ liệu: chỉ trỏ tới các kho, mỗi agent một LLM / prompt / tham số | `service/agent/profiles.py` |
| Debug câu trả lời sai | Mỗi câu trả lời lưu kèm chunk đã dùng, prompt đầy đủ, thời gian từng bước | `messages.meta`, nút "Prompt" |
| Tích hợp vào sản phẩm khác | `POST /agents/{id}/ask` trả JSON; hoặc hội thoại + SSE như trang QA | Trang agent → "Tích hợp" |
| Bí mật | API key LLM chỉ nằm trong `.env` của server, client chỉ biết "đã có key" | `/config` |

---

## 8. Giới hạn của demo, bước tiếp theo

| Giới hạn | Hướng nâng cấp |
|----------|----------------|
| Embedding yếu với từ khoá chính xác, mã số | **Hybrid search**: BM25 / Atlas Search full-text + vector, trộn điểm bằng Reciprocal Rank Fusion |
| top-k theo cosine chưa chắc là đoạn tốt nhất | **Reranker** cross-encoder (`BAAI/bge-reranker-v2-m3`): lấy top 20 rồi chấm lại, giữ top 5 |
| Câu hỏi nối tiếp tìm sai chunk | **Query rewriting**: nhờ LLM viết lại câu hỏi đầy đủ từ history trước khi embedding |
| Chế độ `local` tải mọi vector của kho vào RAM | Dùng `atlas`, hoặc vector DB riêng (Qdrant, pgvector) khi vượt vài trăm nghìn chunk |
| Worker nền là thread trong process API | Hàng đợi riêng (Celery / RQ / arq + Redis) để scale nhiều worker, retry |
| Không có đăng nhập / phân quyền | Auth (JWT, OAuth) + chủ sở hữu cho kho / agent / hội thoại; rate limit cho `/ask` |
| PDF scan không có chữ | OCR (Tesseract, PaddleOCR) trước khi chia chunk |
| Chưa đo được chất lượng | Bộ câu hỏi–đáp án mẫu + chấm hit-rate của Retrieval và độ đúng của câu trả lời |
| Chunk cắt theo ký tự | Chunk theo cấu trúc (heading Markdown, mục lục PDF), hoặc semantic chunking |

---

## 9. Bản đồ code

| Phần | py-server | util4us |
|------|-----------|---------|
| Kiểu dữ liệu | `src/schemas/agent/` | `src/types/agent.ts` |
| Endpoint / client API | `src/api/agent.py` | `src/lib/agent-api.ts` |
| MongoDB, index, cấu hình | `src/service/agent/db.py` | trạng thái DB ở chân sidebar |
| Tách chữ + chia chunk | `src/service/agent/ingestion/extract.py`, `ingestion/chunking.py` | `(studio)/agent/lab/_components/chunking-lab/` |
| Embedding | `src/service/agent/ingestion/embedding.py` | `(studio)/agent/lab/_components/embedding-lab/` |
| Hàng đợi xử lý tài liệu | `src/service/agent/ingestion/pipeline.py` | `(studio)/agent/knowledge/[kbId]/_components/kb-detail/` |
| Knowledge base + tài liệu | `src/service/agent/kb.py` | `(studio)/agent/knowledge/` |
| Retrieval (local / atlas) | `src/service/agent/rag/retrieval.py` | `.../kb-search/`, nguồn ở trang QA |
| Agent | `src/service/agent/profiles.py` | `(studio)/agent/agents/` |
| Prompt, gọi LLM, hội thoại, SSE, ask | `src/service/agent/rag/chat.py`, `agent/llm/` (`openai_compat.py`, `ollama.py`, `claude.py`) | `(studio)/agent/qa/` |
| Lab, tổng quan | `src/service/agent/lab.py`, `agent/config.py` | `(studio)/agent/lab/`, `(studio)/agent/page.tsx` |

Client nằm trong `util4us/src/app/(studio)/`: layout chung (theme, font, cấu hình) cho console `/agent` (gồm cả hỏi đáp `/agent/qa`). Theme ở `src/styles/studio-theme.css`. System prompt mặc định là `DEFAULT_SYSTEM_PROMPT` trong `service/agent/profiles.py`; mỗi agent có bản riêng sửa được trên UI.
