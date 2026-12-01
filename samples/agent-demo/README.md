# Bộ tài liệu demo RAG — HauWorks

Bảy tài liệu tiếng Anh của **HauWorks, một công ty phần mềm hư cấu** (khoảng 140 nhân viên,
4 văn phòng), viết riêng cho demo RAG Studio. Không mô tả tổ chức hay người thật nào.

Chỉ upload các file trong `docs/`. README này là kịch bản, **không** upload.

| File | Định dạng | Nội dung |
|------|-----------|----------|
| `hauworks-employee-handbook.pdf` | PDF, 8 trang | Giới thiệu công ty, onboarding, giờ làm, làm từ xa, nghỉ phép, lương & phúc lợi, đánh giá, quy tắc ứng xử, nghỉ việc |
| `hauworks-expense-policy.docx` | Word, có bảng | Hạn mức duyệt, thẻ công ty, công tác, tiếp khách, thiết bị, kiểm toán, khoản không hoàn tiền |
| `hauworks-it-security-policy.docx` | Word, có bảng | Mật khẩu, MFA, thiết bị, quyền truy cập, mất máy, phishing, phân loại dữ liệu, mức độ sự cố |
| `hauworks-travel-and-holidays-2026.xlsx` | Excel, 5 sheet | Trần giá khách sạn, per diem, ngày lễ theo văn phòng, thiết bị theo vai trò |
| `hauworks-git-history.xlsx` | Excel, 6 sheet | Tóm tắt commit theo ngày và theo tuần, ~250 commit trong 4 tuần, người đóng góp, release |
| `hauworks-bug-reports.docx` | Word | 12 bug (mã `HW-2xx`, mã lỗi `PAY-502`, `AUTH-401`, `DB-1205`…): trạng thái, nguyên nhân, cách sửa, commit liên quan; báo cáo tuần |
| `hauworks-leave-records.xlsx` | Excel, 4 sheet + biểu đồ | Số người nghỉ từng ngày tuần trước (kèm biểu đồ cột), đơn nghỉ phép, số ngày phép còn lại |

## Ngày tháng — đọc trước khi demo

Git history và nghỉ phép được sinh **tương đối so với "hôm nay"**. Bộ hiện tại sinh cho
**2026-11-30** (thứ Hai): "yesterday" = 2026-11-29, "last week" = 23–29/11/2026.

Server đưa ngày hôm nay vào prompt và tự thêm ngày cụ thể vào câu truy vấn khi gặp
"yesterday", "last week"… (`src/service/agent/rag/clock.py`). Demo vào ngày khác thì chọn một trong hai:

- Sinh lại dữ liệu cho ngày demo: `python scripts/make_agent_demo_docs.py samples/agent-demo/docs` (cần `pip install fpdf2`), rồi upload lại.
- Hoặc giữ dữ liệu và cố định ngày: thêm `AGENT_TODAY=2026-11-30` vào `py-server/.env`, restart server.

## Dựng demo

1. Tạo knowledge base **HauWorks** (`bge-base-en`, chunk_size 800, overlap 150), upload cả 7 file. Mất khoảng 20 giây trên CPU.
2. Tạo agent **HauWorks assistant** (temperature 0.2, **top_k 5**) gắn kho trên. Cần API key của ít nhất một provider (Groq / Gemini / OpenRouter) trong `py-server/.env`, hoặc LLM local (`AGENT_URL` / `AGENT_MODEL`, Ollama).
3. Hỏi ở `/agent/qa` (mục **Q&A** trong sidebar), mở **sources** và **Prompt** sau mỗi câu trả lời.

## 1. Git history và bug

| Câu hỏi | Đáp án đúng (dữ liệu ngày 2026-11-30) | Nguồn |
|---------|---------------------------------------|-------|
| How many people committed yesterday, and who? | 4 người, 5 commit: Alice Nguyen, Ben Carter, Farid Haddad, Quinn Adams (Chủ nhật, hotfix) | git-history, *Daily summary* |
| Tell me about error PAY-502. | HW-231: checkout timeout, connection pool cạn do retry không có timeout; Critical | bug-reports |
| Is PAY-502 resolved? | Đã sửa hôm qua (29/11) bằng hotfix api v4.18.1 của Ben Carter | bug-reports, *Releases* |
| Is the Safari login loop fixed? | Chưa: HW-234 đang In progress (Chloe Tran), có workaround | bug-reports |
| What is HW-249 and who owns it? | Webhook retry bị rate limiter chặn (WEBHOOK-429), Open, mới báo hôm qua, Ben Carter | bug-reports |
| What caused the nightly backup failure? | HW-245 / DB-1205: job dọn snapshot cũ bị tắt nên đầy đĩa | bug-reports |
| How many commits were made last week? | 61 commit của 10 người (23–29/11) | git-history, *Weekly summary* |
| Which bugs are still open? | HW-238, HW-247, HW-249 (Open); HW-234, HW-241 (In progress) | bug-reports, *Status overview* |

## 2. Nghỉ phép

| Câu hỏi | Đáp án đúng | Nguồn |
|---------|-------------|-------|
| How many people were on leave each day last week? Give me a table. | Thứ 2: 4, thứ 3: 5, thứ 4: 5, thứ 5: 4, thứ 6: 4 — tổng 22 ngày-người | leave-records, *Last week* |
| Who was on leave last Wednesday? | Ben Carter, Mia Johnson (PTO), Hugo Martin (Bereavement), Olivia Park (Volunteering), Peter Novak (Parental) | *Last week* |
| Is Isabel Rossi's leave request approved? | Chưa, đang Pending | *Leave requests* |
| Why was Farid Haddad's request declined? | Trùng với đợt release freeze | *Leave requests* |
| How many vacation days do I get per year? | 20 ngày PTO, +2 sau 3 năm, +5 sau 5 năm | handbook, POL-HR-014 |

**Về "tạo đồ thị":** file Excel có sẵn biểu đồ cột cho tuần trước (mở bằng Excel để xem).
Chatbot hiện chỉ trả về chữ và bảng Markdown; nó **không vẽ được biểu đồ**. Hỏi "Give me a
table" thì sẽ nhận bảng số liệu đúng. Hiển thị biểu đồ trong trang QA là một tính năng riêng
cần làm thêm ở client.

## 3. Câu hỏi "bẫy" cho thấy giới hạn của RAG

| Câu hỏi | Điều muốn cho thấy |
|---------|--------------------|
| How much annual leave do I have? | **Từ đồng nghĩa**: tài liệu viết "PTO", embedding vẫn tìm ra |
| Can I bring my cat to the office? | **Phủ định + điều kiện**: chỉ chó, chỉ thứ Sáu |
| Can a remote employee in the office 2 days a week get the 500 USD stipend? | **Ghép 2 tài liệu**: handbook + expense policy |
| How many commits did Ben Carter make in total? | **Đếm trên dữ liệu lớn**: RAG chỉ thấy top-k đoạn, không đếm được ~250 dòng commit. Sheet *Contributors* có sẵn số tổng nên vẫn trả lời được; xoá sheet đó đi là agent sẽ đếm sai |
| What is HauWorks' stock price? | **Không có trong tài liệu**: agent phải nói không biết |
| And what about the secondary caregiver? (hỏi ngay sau câu về parental leave) | **Câu hỏi nối tiếp**: retrieval chỉ dùng câu mới |

## 4. Kết quả đo sẵn

Try Retrieval, top_k 5, ngày 2026-11-30, 7 file → 166 chunk. Đo xem đoạn chứa đáp án có lọt vào top 5 không, với 15 câu ở mục 1–2:

| Model | Lọt top 5 | Ghi chú |
|-------|:---------:|---------|
| `bge-base-en` | **15/15** | Các câu "yesterday", PAY-502, backup, nghỉ phép tuần trước đều đúng |
| `minilm` | 14/15 | Trượt câu "How many people committed yesterday?" |

Bài học về chuẩn bị dữ liệu, rút ra khi làm bộ tài liệu này:

- Bản đầu tiên chỉ ghi mã bug ở tiêu đề, nên chunk phía sau mất mã và retrieval lấy nhầm bug khác. Ghi mã + tên bug ở **đầu mỗi dòng** thì hết.
- Ghi ngày cả dạng `2026-11-29` lẫn `Sunday, November 29, 2026` giúp câu hỏi dùng chữ khớp được.
- Câu hỏi tổng hợp (đếm, cộng) cần **bảng tóm tắt có sẵn** (*Daily summary*, *Weekly summary*, *Contributors*): RAG tìm đoạn văn chứ không chạy phép tính.
