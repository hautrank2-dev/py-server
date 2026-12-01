# Chạy Gemma 3 trên máy ảo Linux và kết nối Agent từ Windows

Model được chọn là **`gemma3:4b` của Google**, khác họ với **`qwen3:4b` của Qwen** đang chạy trên Windows. Gemma phù hợp để thử hỏi đáp và tóm tắt tài liệu trong Agent hiện tại. Bản Ollama này có dung lượng tải khoảng **3,4 GB**, hỗ trợ nhiều ngôn ngữ; dung lượng RAM khi chạy còn phụ thuộc context và số lượt xử lý đồng thời. Xem [model Gemma 3 trên Ollama](https://ollama.com/library/gemma3:4b).

Hướng dẫn dùng **Ubuntu Server 24.04 LTS**, Ollama chạy bằng systemd và xử lý bằng CPU. Chỉ cài Ollama và Gemma trong VM; backend `py-server`, giao diện và MongoDB có thể tiếp tục chạy ở nơi hiện tại. Chất lượng trên tài liệu thực tế cần được so sánh với Qwen bằng cùng câu hỏi và nguồn tài liệu.

## 1 Chuẩn bị máy ảo

Cấu hình khởi điểm đề xuất để thử một người dùng, context 4K:

| Thành phần | Cấp cho VM |
| --- | --- |
| CPU | 4 vCPU, có thể tăng lên 8 nếu máy chủ còn tài nguyên |
| RAM | 8 GB để bắt đầu; nên cấp 12–16 GB nếu có thể |
| Đĩa | 40 GB, ưu tiên SSD |
| Hệ điều hành | Ubuntu Server 24.04 LTS 64 bit |
| Mạng | VM tải được Internet; máy chạy backend truy cập được IP của VM |

Đây là cấu hình thử nghiệm, không phải mức bảo đảm tốc độ. Giữ đủ RAM cho Windows và các ứng dụng khác. CPU có thể trả lời chậm, nhất là lúc nạp model lần đầu. GPU trên Windows chỉ dùng được trong Linux khi đã cấu hình cơ chế chia sẻ hoặc passthrough phù hợp; việc có card đồ họa ở máy chủ chưa có nghĩa VM sử dụng được card đó.

Luồng kết nối:

```text
Trình duyệt → py-server trên máy A → HTTP → Linux VM trên máy Windows B
                                         Ollama + gemma3:4b
```

Máy A có thể chính là Windows B. Địa chỉ cần điền vào backend là địa chỉ VM mà **máy A truy cập được**.

## 2 Cấu hình mạng máy ảo

Nếu backend nằm trên máy khác với máy Windows chứa VM, nên cho VM có IP cùng mạng LAN:

- **Hyper-V:** tạo External Virtual Switch gắn với card mạng đang dùng, cho phép hệ điều hành quản lý chia sẻ card đó, rồi gắn Network Adapter của VM vào switch. Xem [hướng dẫn virtual switch của Microsoft](https://learn.microsoft.com/en-us/windows-server/virtualization/hyper-v/get-started/create-a-virtual-switch-for-hyper-v-virtual-machines).
- **VMware:** chọn chế độ Bridged cho Network Adapter.
- **VirtualBox:** chọn Bridged Adapter và đúng card mạng của Windows.

Đổi virtual switch có thể làm kết nối mạng của Windows gián đoạn ngắn. Nếu mạng Wi-Fi hoặc mạng công ty không cho VM nhận IP trực tiếp, cần dùng mạng NAT với port forwarding do phần mềm ảo hóa cung cấp. Khi đó backend trỏ tới IP và cổng được forward của máy Windows chứa VM.

Nếu backend chạy ngay trên Windows chứa VM, mạng nội bộ hoặc NAT có thể dùng được khi Windows truy cập trực tiếp được IP của VM. Không mặc định coi IP NAT là truy cập được từ mọi máy trong LAN.

Trong Linux, xem IP:

```bash
hostname -I
ip -4 addr
```

Ví dụ xuyên suốt bên dưới:

| Máy | IP ví dụ |
| --- | --- |
| Linux VM chạy Gemma | `192.168.1.50` |
| Máy chạy backend | `192.168.1.20` |

**Thay hai IP ví dụ bằng IP thực tế.** Nếu backend và VM ở cùng máy vật lý, IP nguồn có thể là IP của adapter mạng ảo trên Windows. Nên giữ IP VM ổn định bằng DHCP reservation hoặc cấu hình mạng phù hợp.

## 3 Cài Ollama trong Linux

Chạy trong terminal Ubuntu:

```bash
sudo apt update
sudo apt install -y curl ca-certificates
curl -fsSL https://ollama.com/install.sh -o /tmp/install-ollama.sh
sh /tmp/install-ollama.sh
sudo systemctl enable --now ollama
systemctl is-active ollama
ollama --version
```

Kết quả `is-active` phải là `active`. Dùng bản Ollama ổn định hiện hành. Cách cài và quản lý service được mô tả trong [Ollama trên Linux](https://docs.ollama.com/linux).

Nếu service chưa chạy:

```bash
sudo systemctl status ollama --no-pager
sudo journalctl -u ollama -n 80 --no-pager
```

## 4 Tải và thử Gemma trong VM

```bash
ollama pull gemma3:4b
ollama list
ollama run gemma3:4b
```

Nhập câu thử:

```text
Trả lời bằng tiếng Việt. RAG là gì? Giải thích trong 3 câu ngắn.
```

Gõ `/bye` để thoát. Model chỉ cần tải lần đầu; các lần sau dùng bản đã lưu trên đĩa.

Kiểm tra API ngay trong Linux:

```bash
curl -fsS http://127.0.0.1:11434/api/tags
curl -fsS http://127.0.0.1:11434/v1/models
```

Danh sách phải chứa `gemma3:4b`. Backend của dự án dùng endpoint tương thích OpenAI `/v1/chat/completions`; xem [API tương thích OpenAI của Ollama](https://docs.ollama.com/api/openai-compatibility).

## 5 Cho phép backend kết nối tới Ollama

Ollama mặc định chỉ nghe ở localhost. Mở cấu hình service:

```bash
sudo systemctl edit ollama
```

Đặt nội dung sau vào phần cấu hình được lưu của editor:

```ini
[Service]
Environment="OLLAMA_HOST=0.0.0.0:11434"
Environment="OLLAMA_CONTEXT_LENGTH=4096"
Environment="OLLAMA_NUM_PARALLEL=1"
```

Lưu, thoát editor và áp dụng:

```bash
sudo systemctl daemon-reload
sudo systemctl restart ollama
sudo systemctl status ollama --no-pager
sudo ss -lntp 'sport = :11434'
```

Cổng phải nghe trên `0.0.0.0:11434` hoặc địa chỉ tương đương cho phép kết nối từ ngoài VM. Giới hạn context 4K và một request đồng thời giúp bắt đầu với ít RAM hơn. Cách đặt biến môi trường và kiểm tra CPU/GPU có trong [Ollama FAQ](https://docs.ollama.com/faq).

Nếu Ubuntu **đang bật UFW**, cho phép máy backend qua cổng này:

```bash
sudo ufw status
sudo ufw allow from 192.168.1.20 to any port 11434 proto tcp
```

Thay IP bằng nguồn kết nối thực tế. Nếu UFW báo `inactive`, rule chưa được thực thi; dùng firewall đang quản lý VM hoặc cấu hình UFW, bao gồm quyền SSH cần thiết, trước khi bật. Ollama local không yêu cầu xác thực API, nên chỉ cho máy cần thiết truy cập và giữ cổng trong mạng tin cậy.

## 6 Kiểm tra từ máy Windows chạy backend

Mở PowerShell **trên máy chạy `py-server`**:

```powershell
$gemmaVmIp = "192.168.1.50"
Test-NetConnection -ComputerName $gemmaVmIp -Port 11434
$gemmaModels = Invoke-RestMethod -Uri "http://${gemmaVmIp}:11434/v1/models"
$gemmaModels.data | Select-Object id
```

Điều kiện đạt: `TcpTestSucceeded` là `True` và có model `gemma3:4b`.

Tiếp tục gọi thử đúng loại API backend dùng:

```powershell
$gemmaRequest = @{
    model = "gemma3:4b"
    messages = @(
        @{ role = "system"; content = "Answer briefly." }
        @{ role = "user"; content = "Explain RAG in three sentences." }
    )
    stream = $false
    temperature = 0.2
} | ConvertTo-Json -Depth 5

$gemmaAnswer = Invoke-RestMethod `
    -Uri "http://${gemmaVmIp}:11434/v1/chat/completions" `
    -Method Post `
    -ContentType "application/json" `
    -Body $gemmaRequest `
    -TimeoutSec 180

$gemmaAnswer.choices[0].message.content
```

Model có thể cần thời gian nạp lần đầu. Bài kiểm tra dùng 180 giây; client LLM hiện tại của dự án đặt timeout 120 giây, vì vậy cần chú ý nếu VM dùng CPU quá chậm.

## 7 Kết nối với Agent của dự án

Trong file `py-server/.env` **ở máy chạy backend**, thay hai dòng thành:

```dotenv
AGENT_URL=http://192.168.1.50:11434
AGENT_MODEL=gemma3:4b
```

URL viết bình thường, không có ký tự `\` trước dấu `:` hoặc ở cuối. Code tự thêm `/v1` khi URL chỉ có host và port. `localhost` trong file này là máy chạy backend, nên phải dùng IP VM khi Ollama chạy ở VM.

Kiểm tra nếu có `OLLAMA_BASE_URL` hoặc `OLLAMA_MODEL` trong file `.env` hoặc môi trường tiến trình: hai biến này được ưu tiên hơn `AGENT_URL` và `AGENT_MODEL`. Cập nhật chúng tương ứng hoặc bỏ giá trị ghi đè cũ.

Khởi động lại `py-server` bằng cách bạn đang dùng. Nếu chạy trực tiếp trong PowerShell, dừng tiến trình bằng Ctrl+C rồi chạy lại trong thư mục `py-server`:

```powershell
.\.venv\Scripts\python.exe run.py
```

Trong phần tạo hoặc sửa agent:

1. Chọn provider **Ollama**.
2. Đặt model thành **`gemma3:4b`**. Nếu để trống, backend dùng model mặc định từ môi trường.
3. Lưu, gắn knowledge base cần dùng rồi hỏi thử.

Agent đã lưu rõ `qwen3:4b` vẫn ưu tiên tên đó dù đổi `.env`; cần sửa model của agent. Đổi LLM không yêu cầu tạo lại vector tài liệu khi giữ nguyên model embedding và cách chia chunk.

### Giữ cả Qwen trên Windows và Gemma trong VM

Nếu muốn dùng song song, có thể giữ nguyên hai biến `AGENT_*` đang trỏ tới Qwen và cấu hình một agent khác qua API backend:

```json
{
  "provider": "custom",
  "base_url": "http://192.168.1.50:11434",
  "model": "gemma3:4b"
}
```

Đây là phần trường LLM để gửi trong `PATCH /api/agent/agents/{agent_id}` của một agent riêng đã tạo, không phải toàn bộ payload tạo agent. Backend đã hỗ trợ provider `custom`; giao diện hiện tại có thể chưa cho chọn provider này. Ollama local không cần key riêng. Nếu `CUSTOM_API_KEY` đã có giá trị, SDK sẽ gửi giá trị đó và Ollama local bỏ qua.

## 8 Xử lý lỗi thường gặp

| Hiện tượng | Kiểm tra và xử lý |
| --- | --- |
| Trong VM gọi được nhưng Windows không gọi được | Kiểm tra IP, chế độ mạng, `OLLAMA_HOST`, kết quả `ss` và firewall. NAT có thể cần forward cổng. |
| `Connection refused` | Kiểm tra service đang chạy và đang nghe đúng địa chỉ/cổng. |
| Kết nối chờ rồi timeout | Kiểm tra đường mạng và firewall trước; nếu TCP đã thông nhưng chat chậm, kiểm tra CPU/RAM. |
| `Model not found` | Chạy `ollama list` trong VM; tên phải đúng `gemma3:4b`. Kiểm tra backend có còn trỏ tới Ollama Windows không. |
| Agent vẫn gọi Qwen | Kiểm tra provider, model đã lưu theo agent, các biến `OLLAMA_*` ghi đè và việc restart backend. |
| Thiếu RAM hoặc trả lời quá chậm | Dùng một request mỗi lần, giảm số đoạn retrieval và lịch sử chat; tăng RAM/vCPU trong khả năng máy chủ. |
| Sau khi khởi động lại VM mất kết nối | Kiểm tra IP VM có đổi không và `systemctl is-enabled ollama`. |

Khi model đang chạy, xem nó dùng CPU hay GPU:

```bash
ollama ps
free -h
sudo journalctl -u ollama -n 80 --no-pager
```

## 9 So sánh với model đang có

Dùng cùng knowledge base, system prompt, `top_k` và các câu hỏi để so Qwen với Gemma. Bắt đầu bằng `temperature = 0.2`, `top_k = 3`, `history_turns = 1` trên cấu hình agent. `top_k` ở đây là **số đoạn tài liệu được truy xuất** của ứng dụng, khác tham số lấy mẫu của LLM.

Thử một câu có đáp án trong tài liệu, một câu cần tổng hợp nhiều đoạn và một câu ngoài phạm vi tài liệu. Kiểm tra nội dung, trích nguồn và thời gian trả lời. Đổi LLM chỉ thay bước sinh câu trả lời; khả năng tìm đúng tài liệu còn phụ thuộc model embedding và cấu hình retrieval.
