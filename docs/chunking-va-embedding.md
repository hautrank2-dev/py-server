# Chunking và Embedding trong RAG: từ file tài liệu đến vector

> Ghi chú học tập dựa trên project **RAG Studio** (py-server + util4us) và bộ tài liệu demo HauWorks.
> Mọi con số trong bài được đo trên code và dữ liệu thật, model `bge-base-en`, `chunk_size` 800, `chunk_overlap` 150.

## TL;DR

- **Chunking** là **cắt chữ**: tài liệu dài thành nhiều đoạn ngắn. Đầu vào và đầu ra đều là chữ, không dùng AI.
- **Embedding** là **đổi chữ thành số**: mỗi đoạn thành một vector, ví dụ 768 con số. Bước này dùng một model AI.
- Hai đoạn **cùng nghĩa** cho ra hai vector **gần nhau**, dù không có từ nào chung. Khi hỏi, câu hỏi cũng được đổi thành vector, rồi hệ thống lấy những chunk có vector gần câu hỏi nhất để đưa cho LLM đọc.

---

## 1. Bức tranh tổng thể

```mermaid
flowchart TB
    subgraph Upload["Lúc upload (chạy 1 lần)"]
        direction LR
        A["File<br/>pdf · docx · xlsx · txt · md"] --> B["extract_sections<br/>file → chữ, chia theo trang/sheet"]
        B --> C["chunk_sections<br/>cắt ~800 ký tự, overlap 150"]
        C --> D["embed_passages<br/>mỗi chunk → 768 số"]
        D --> E[("MongoDB · chunks<br/>text + vector")]
    end
    subgraph Ask["Lúc hỏi (mỗi câu hỏi)"]
        direction LR
        Q["Câu hỏi"] --> R["embed_query<br/>cùng model → 768 số"]
        R --> S["So cosine với mọi vector<br/>lấy top 5 chunk"]
        S --> L["LLM đọc chữ của 5 chunk<br/>và trả lời"]
    end
    E --> S
```

| Bước | Đầu vào → đầu ra | Có dùng AI? | Code |
|---|---|---|---|
| Extract | file (bytes) → `list[AgentSectionDto]` | Không | `ingestion/extract.py` · `extract_sections()` |
| Chunking | section → `list[AgentChunkDto]` | Không | `ingestion/chunking.py` · `chunk_sections()` |
| Embedding | chữ → ma trận số `(N, 768)` | **Có** | `ingestion/embedding.py` · `embed_passages()` |
| Lưu | chunk + vector → MongoDB | Không | `ingestion/pipeline.py` · `_process()` |
| Tìm | câu hỏi → top-k chunk | **Có** (embed câu hỏi) | `retrieval.py` · `search()` |

**Hình dung đơn giản:** chunking là cắt hồ sơ thành từng tấm thẻ; embedding là ghi lên mỗi thẻ một "địa chỉ theo nghĩa"; tìm kiếm là lấy những thẻ có địa chỉ gần với địa chỉ của câu hỏi.

---

## 2. Bước 1 · Extract: biến file thành chữ

PDF, docx và xlsx không phải văn bản thuần. PDF là luồng lệnh vẽ, docx và xlsx là file zip chứa XML. Chunking và embedding chỉ làm việc được với chuỗi chữ, nên phải có một bước **đọc** file trước.

`extract_sections()` làm 4 việc:

1. Kiểm tra đuôi file.
2. Đọc file bằng thư viện tương ứng và chia thành **section**.
3. Chuẩn hóa chữ: Unicode về NFC, gộp khoảng trắng thừa.
4. Bỏ section rỗng. PDF scan chỉ chứa ảnh nên không đọc ra chữ, cần OCR trước.

| Loại | Thư viện | Section | `page` |
|---|---|---|---|
| PDF | pypdf | **mỗi trang** một section | 1, 2, 3… |
| Excel | openpyxl | **mỗi sheet** một section; mỗi hàng đổi thành câu `"Cột: giá trị; …"` | số thứ tự sheet |
| Word | python-docx | cả file một section; bảng nối vào cuối dạng `ô \| ô \| ô` | `None` |
| txt, md | đọc thẳng | cả file một section | `None` |

**Ví dụ thật**: handbook PDF cho ra 8 section.

```python
[
  AgentSectionDto(page=1, text='HauWorks Employee Handbook\nVersion 4.0, effective January 1, 2026. ...'),  # 954 ký tự
  AgentSectionDto(page=2, text='2. Onboarding\nPolicy code: POL-HR-002\nEvery new employee gets ...'),       # 1489 ký tự
  AgentSectionDto(page=3, text='4. Remote work\nPolicy code: POL-HR-021\nOffice-based employees ...'),      # 805 ký tự
  ...
]
```

Excel cho ra mỗi sheet một section, và các hàng đã thành câu:

```python
AgentSectionDto(page=1, text='Sheet: Last week\n\nDate: 2026-11-23; Day: Monday, November 23, 2026; People on leave: 4; PTO: 2; ...')
```

**Vì sao cần section?** Section mang **vị trí** (trang hoặc sheet). Chunk được cắt **bên trong** từng section, nên không bao giờ vắt qua 2 trang, và mỗi chunk biết nó đến từ trang nào. Nhờ đó câu trả lời trích được nguồn "p. 2" hoặc "sheet 1".

> Embedding không hiểu dữ liệu dạng lưới như "ô C7 = 4". Vì vậy Excel được đổi thành câu `"People on leave: 4"`: chunk đứng riêng vẫn đủ nghĩa.

---

## 3. Bước 2 · Chunking: cắt section thành chunk

### Quy tắc

- Section **≤ `chunk_size`** → giữ nguyên thành **1 chunk**.
- Section **> `chunk_size`** → cắt thành nhiều chunk, mỗi chunk khoảng 800 ký tự.
- **Không bao giờ gộp 2 section**, nên số chunk luôn ≥ số section. Ví dụ: handbook có 8 section thành 15 chunk; leave-records có 4 sheet thành 13 chunk.
- Cắt ở **ranh giới tự nhiên** lớn nhất có thể: đoạn văn trước, rồi đến câu, rồi đến từ. Nhờ vậy chunk ít khi bị đứt giữa câu.

### Overlap: chunk sau mở đầu bằng đuôi chunk trước

![Section thành chunk và phần overlap](images/chunking-embedding/1-section-to-chunks.png)

*Trang 2 của handbook (1,489 ký tự) cắt thành 3 chunk. Phần xanh đậm là overlap: khoảng 150 ký tự cuối của chunk trước được lặp lại ở đầu chunk sau.*

- Overlap **chỉ có giữa các chunk trong cùng section**. Chunk đầu của mỗi trang hay sheet không mang theo gì từ trang trước.
- Phần lặp dài **khoảng** 150 ký tự (đo được 132–149), vì được cắt cho bắt đầu bằng một từ trọn vẹn.
- **Mục đích:** một ý nằm ngay chỗ cắt vẫn còn nguyên trong ít nhất một chunk. Ví dụ: tiêu đề "2. Devices" rơi xuống cuối chunk trước, nhờ overlap nên vẫn có mặt ở đầu chunk sau, nơi chứa nội dung của mục đó.
- **Cái giá:** lưu và embed thêm khoảng 20%.

### Một chunk trông như thế nào

```python
AgentChunkDto(page=2, text='all roles; it can be extended once by 1 month with written reasons. 3. Working hours\n ...')
```

Chunk là **chữ gốc của tài liệu**, chỉ được dọn khoảng trắng. Chunk không phải bản tóm tắt và không do AI viết. Đầu chunk trông như bị cắt cụt ("all roles; …") chính là phần overlap.

### Ước lượng số chunk

```
section ≤ chunk_size  →  1 chunk
section > chunk_size  →  khoảng  số ký tự ÷ (chunk_size − overlap)  =  số ký tự ÷ 650
```

| Tài liệu HauWorks | Ký tự | Chunk |
|---|---:|---:|
| git-history.xlsx | 59,503 | 98 |
| bug-reports.docx | 17,282 | 31 |
| employee-handbook.pdf | 8,563 | 15 |
| leave-records.xlsx | 7,533 | 13 |
| travel-and-holidays.xlsx | 3,366 | 8 |
| expense-policy.docx | 4,290 | 7 |
| it-security-policy.docx | 3,403 | 6 |
| **Tổng** | | **178** |

---

## 4. Bước 3 · Embedding: đổi chunk thành vector

### Vector, dim, ma trận

**Vector** là một dãy số dùng làm tọa độ. Tọa độ GPS `[21.03, 105.85]` có 2 số, nên **dim = 2**. Embedding là tọa độ trong **"không gian ý nghĩa"**: các đoạn chữ cùng nghĩa nằm gần nhau.

Ví dụ đồ chơi với 3 chiều do người tự đặt tên, chỉ để minh họa:

| Đoạn chữ | "nghỉ phép" | "tiền bạc" | "máy tính" |
|---|---:|---:|---:|
| "Employees get 20 days of PTO" | **0.9** | 0.1 | 0.0 |
| "How much annual leave do I have?" | **0.8** | 0.0 | 0.1 |
| "Laptop stipend is 500 USD" | 0.0 | **0.7** | **0.6** |

Câu 1 và 2 không có từ nào chung nhưng tọa độ gần nhau.

Model thật khác ví dụ ở 2 điểm:
- Nó có **768 chiều** (`bge-base-en`) hoặc 384 chiều (`minilm`).
- **Không chiều nào có tên.** Model tự học cách xếp tọa độ, nên nhìn từng con số không đọc ra gì; chỉ **khoảng cách giữa các vector** là có ý nghĩa.

**dim** là số con số trong mỗi vector. Nó do **kiến trúc model** quyết định, không phải do bạn. Vector của hai model khác nhau **không so được với nhau**.

**Ma trận** là các vector xếp chồng: **mỗi hàng là một chunk, mỗi cột là một chiều.**

![Ma trận embedding 6 x 768](images/chunking-embedding/2-embedding-matrix.png)

*`embed_passages()` với 6 chunk của IT security policy trả về ma trận `(6, 768)`. Mỗi vạch màu là giá trị của một chiều.*

```
                 chiều 0   chiều 1   chiều 2  …  chiều 767
chunk 0  →   [   0.0021,  -0.0069,   0.0111,  …  ]
chunk 1  →   [  -0.0122,   0.0204,   0.0135,  …  ]
…
shape = (6, 768),  dtype = float32,  mỗi chunk = 3,072 byte
```

Mỗi hàng được **chuẩn hóa về độ dài 1** (‖v‖ = 1). Vì vậy các số rất nhỏ, và cosine giữa hai vector chỉ còn là tích vô hướng.

### Bên trong `embed_passages`

Code của project chỉ khoảng 15 dòng: gọi `SentenceTransformer.encode()` với `normalize_embeddings=True`. Bên trong, model `bge-base-en` có 3 tầng:

```mermaid
flowchart LR
    T["Chunk (chữ)<br/>'HauWorks IT and Security Policy…'"] --> K["1 · Tokenize<br/>[CLS] ha ##uw ##or ##ks it and …<br/>170 token → 170 số nguyên"]
    K --> M["2 · Transformer (BERT 12 tầng)<br/>mỗi token → 768 số<br/>ra (170, 768)"]
    M --> P["3 · Pooling<br/>lấy vector của [CLS]<br/>ra (768,)"]
    P --> N["4 · Normalize<br/>chia cho độ dài<br/>‖v‖ = 1"]
```

| Bước | Ví dụ thật với chunk 0 |
|---|---|
| Tokenize | Chữ thường hóa và tách thành mảnh: "HauWorks" thành `ha ##uw ##or ##ks`. Thêm `[CLS]` vào đầu. Chunk **dài hơn 512 token thì bị cắt đuôi** |
| Transformer | Mỗi token "nhìn" mọi token khác để hiểu ngữ cảnh. Ra `(170, 768)` |
| Pooling | `bge` lấy vector của `[CLS]` (CLS pooling). `minilm` lấy trung bình mọi token (mean pooling) |
| Normalize | `0.0331 / 15.93 = 0.0021`, đúng bằng dim 0 trong ma trận ở trên |

**Thời gian trên CPU:**
- Lần gọi đầu khoảng 9.5 giây, chủ yếu là nạp model 440MB vào RAM.
- Các lần sau khoảng 40 ms mỗi chunk. File git-history (98 chunk) mất khoảng 17 giây.

> `sentence-transformers` là **thư viện chạy ngay trong server**, không phải service bên ngoài. Hugging Face chỉ là nơi tải file model về một lần (cache ở `~/.cache/huggingface`).

---

## 5. Bước 4 · Tìm kiếm: so cosine

Câu hỏi đi qua **cùng model** (`embed_query`). Riêng `bge` thêm câu hướng dẫn vào đầu câu hỏi. Sau đó hệ thống tính cosine với mọi chunk và lấy top-k.

![Xếp hạng cosine cho một câu hỏi](images/chunking-embedding/3-cosine-ranking.png)

*Câu hỏi dùng "lose my laptop", tài liệu viết "lost device", nhưng chunk đúng vẫn đứng đầu. Đây là điều tìm kiếm theo từ khóa không làm được.*

![Bản đồ ý nghĩa của 178 chunk](images/chunking-embedding/4-meaning-map.png)

*178 chunk được nén từ 768 chiều xuống 2 chiều bằng PCA. Chunk cùng tài liệu và cùng chủ đề tụ thành cụm. Ngôi sao là câu hỏi, nét đứt nối tới chunk gần nhất (tính trong không gian 768 chiều thật). Nén xuống 2 chiều làm mất nhiều thông tin, nên trên hình có chỗ trông xa mà thực ra là gần nhất.*

Lưu ý: **điểm tuyệt đối không quan trọng bằng thứ hạng.** Các chunk trong cùng một tài liệu đã có cosine 0.6–0.8 với nhau vì cùng văn phong. Retrieval chỉ dùng thứ tự để chọn top-k.

---

## 6. Lưu trong MongoDB

Quan hệ là **một-nhiều**: một document có nhiều chunk, mỗi chunk trỏ về document của nó.

```js
// collection chunks — mỗi chunk một bản ghi
{
  kb_id:           "6b0d29ff…",
  document_id:     "…",
  index:           3,                 // thứ tự trong document
  page:            2,                 // trang PDF / sheet Excel, null với docx
  text:            "HW-231 (Checkout…",
  n_chars:         776,
  embedding_model: "bge-base-en",
  vectors:         { "bge-base-en": [0.021, -0.044, …] }   // 768 số
}
```

- **Xóa document:** xóa mọi chunk có `document_id` đó.
- **Reprocess, đổi model hoặc đổi `chunk_size`:** xóa chunk cũ rồi tạo lại từ đầu.
- Tìm kiếm dùng **vector**, nhưng LLM đọc **`text`**. Vector chỉ dùng để chọn ra chunk nào.

---

## 7. Chỉ số cần theo dõi khi chunk

| Chỉ số | Vì sao quan trọng | Ở HauWorks (800 / 150) |
|---|---|---|
| **Token mỗi chunk so với giới hạn model** | Vượt giới hạn thì phần đuôi bị bỏ khi embed, retrieval không thấy phần đó | bge (512): 0 chunk vượt · **minilm (256): 50/178 chunk vượt** |
| Độ dài chunk (min / trung vị / max) | Quá ngắn thì thiếu ngữ cảnh; quá dài thì vector bị "trung bình hóa" nhiều ý | 184 / 758 / 799 ký tự |
| Chunk vụn (< 200 ký tự) | Dễ lọt top-k mà không có nội dung | 3 |
| Lưu thêm do overlap | Thường dùng 10–20% `chunk_size` | +21% |
| top_k × độ dài chunk | Lượng context đưa cho LLM | 5 × 800 ≈ 1,200 token |
| **Recall@k** | Tỉ lệ câu hỏi có chunk chứa đáp án lọt top-k: chỉ số quyết định | bge 15/15 · minilm 14/15 |

So sánh 3 cấu hình trên cùng bộ dữ liệu:

| | 400 / 80 | **800 / 150** | 1500 / 200 |
|---|---:|---:|---:|
| Số chunk | 455 | **178** | 93 |
| Trung vị token (bge) | 93 | **239** | 439 |
| Chunk vượt 256 token (minilm) | 0 | **50** | 76 |

**Quy tắc chọn nhanh:**
- Văn bản chính sách, handbook: 800 / 150 với `bge-base-en`.
- Dữ liệu dạng dòng (Excel, log): 400–600 để mỗi chunk tập trung vào ít dòng.
- Dùng `minilm`: `chunk_size` khoảng 500–600.

---

## 8. Những hiểu nhầm thường gặp

1. **"Chunk là bản tóm tắt."** Sai. Chunk là chữ gốc, chỉ được cắt nhỏ (Excel thì được viết lại thành câu).
2. **"Câu hỏi cũng bị chunk."** Sai. Câu hỏi chỉ được embed, và phải dùng **cùng model** với chunk.
3. **"LLM đọc vector."** Sai. Vector chỉ dùng để chọn chunk; LLM đọc **chữ** của chunk.
4. **"Mỗi chiều của vector có ý nghĩa riêng."** Sai. Chỉ khoảng cách giữa các vector có ý nghĩa.
5. **"Loại file quyết định cách chunk."** Sai. Thuật toán chunk giống nhau cho mọi loại; loại file chỉ ảnh hưởng tới bước extract (chữ đọc ra trông thế nào, chia section ra sao).
6. **"RAG đếm và cộng được."** Sai. RAG chỉ tìm đoạn văn. Câu hỏi kiểu "bao nhiêu commit" cần bảng tóm tắt có sẵn trong tài liệu.

---

## 9. Nguồn gốc và những người đặt nền móng

| Năm | Mốc | Ai | Liên quan gì |
|---|---|---|---|
| 1954–1957 | Giả thuyết phân bố (*"You shall know a word by the company it keeps"*) | Zellig Harris, J.R. Firth | Ý tưởng gốc: nghĩa của từ thể hiện qua ngữ cảnh |
| 1970s | Vector space model, cosine similarity | Gerard Salton (Cornell, hệ thống SMART) | Văn bản thành vector, so bằng cosine |
| 2013 | word2vec | Tomas Mikolov và cộng sự (Google) | Embedding hiện đại đầu tiên dùng rộng rãi, cho **từ** |
| 2014 | GloVe | Pennington, Socher, Manning (Stanford) | Một cách khác tạo vector từ |
| 2017 | Transformer (*Attention Is All You Need*) | Vaswani và cộng sự (Google) | Kiến trúc nền của mọi model hiện nay |
| 2018 | BERT | Devlin và cộng sự (Google) | Hiểu ngữ cảnh; nguồn gốc token `[CLS]` và con số 768 |
| 2019 | Sentence-BERT và thư viện `sentence-transformers` | Nils Reimers, Iryna Gurevych (UKP Lab, TU Darmstadt) | Vector cho **cả câu hoặc đoạn**; thư viện mà project dùng |
| 2020 | MiniLM | Microsoft Research | Nền của `all-MiniLM-L6-v2` |
| 2020 | RAG, DPR (dense retrieval) | Patrick Lewis và cộng sự; Karpukhin và cộng sự (Facebook AI) | Đặt tên cho kiến trúc "tìm đoạn rồi sinh câu trả lời" |
| 2023 | BGE (`bge-base-en-v1.5`) | BAAI, Viện Trí tuệ Nhân tạo Bắc Kinh | Model embedding mặc định của project |

Hugging Face (thành lập năm 2016 bởi Clément Delangue, Julien Chaumond và Thomas Wolf) là nơi lưu trữ các model này, và hiện duy trì thư viện `sentence-transformers`.

**Gọn lại:**
- **Tìm kiếm** (Salton): vector và cosine.
- **Học máy** (word2vec, BERT, Sentence-BERT): để model tự học ra vector.
- Ghép hai dòng lại thành **dense retrieval**; thêm LLM ở cuối thành **RAG**.

---

## 10. Cần hiểu đến đâu và đọc gì thêm

| Mức | Cần biết | Đọc |
|---|---|---|
| **Dùng được** (bắt buộc) | chữ → vector; dim do model quyết định; so bằng cosine; cùng model cho câu hỏi và chunk | Bài này |
| **Chẩn đoán lỗi** | tokenize, Transformer, pooling, normalize, giới hạn token | Jay Alammar: *The Illustrated Transformer*, *The Illustrated BERT* |
| **Tự huấn luyện model** | contrastive learning: kéo câu cùng nghĩa lại gần, đẩy câu khác nghĩa ra xa | sbert.net; bài báo Sentence-BERT (2019) |

Thực hành trong project: trang `/agent/lab`.
- **Chunking Lab:** thả file vào và đổi `chunk_size` để xem cách cắt.
- **Embedding Lab:** nhập vài câu để xem token, vector và ma trận cosine.

---

## Phụ lục: vị trí trong code

| Việc | File |
|---|---|
| Nhận upload, trả 202 | `py-server/src/api/agent.py` · `upload_documents_endpoint` |
| Lưu file gốc, đưa vào hàng đợi | `py-server/src/service/agent/kb.py` · `upload_documents` |
| Worker: extract → chunk → embed → lưu | `py-server/src/service/agent/ingestion/pipeline.py` · `_process` |
| Đọc file, chia section, cắt chunk | `py-server/src/service/agent/ingestion/extract.py`, `ingestion/chunking.py` |
| Model embedding, `embed_passages`, `embed_query` | `py-server/src/service/agent/ingestion/embedding.py` |
| Cosine, top-k | `py-server/src/service/agent/rag/retrieval.py` |
| Lab (thử, không lưu) | `py-server/src/service/agent/lab.py` |
