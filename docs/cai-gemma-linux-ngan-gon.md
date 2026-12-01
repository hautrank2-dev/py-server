# Cài Gemma trên Linux để dùng từ xa qua Tailscale

Mục tiêu: chạy **`gemma3:4b` của Google** trên Linux VM, sau đó gửi IP cho người phụ trách kết nối. Model này khác `qwen3:4b` đang có.

Chuẩn bị Ubuntu 24.04, quyền `sudo`, Internet. Cấu hình đề xuất để thử: **4 vCPU, RAM 8 GB trở lên, đĩa 40 GB**. VM có thể dùng mạng NAT. Mở Terminal **trong Linux VM** và chạy lần lượt từng khối lệnh dưới đây. Khi nhập mật khẩu `sudo`, màn hình không hiện ký tự là bình thường.

## 1 Cài Ollama

Ollama là phần mềm dùng để chạy model. Theo [hướng dẫn cài Linux chính thức](https://docs.ollama.com/linux):

```bash
sudo apt update
sudo apt install -y curl ca-certificates
curl -fsSL https://ollama.com/install.sh | sh
sudo systemctl enable --now ollama
systemctl is-active ollama
```

Kết quả cuối phải là `active`. Nếu báo lỗi, dừng và gửi nguyên lỗi cho người phụ trách.

## 2 Tải và thử model

```bash
ollama pull gemma3:4b
ollama run gemma3:4b
```

Chờ tải xong, nhập: `Giải thích RAG bằng tiếng Việt trong 3 câu.` Có câu trả lời là đạt; gõ `/bye` để thoát. Bản tải khoảng 3,4 GB; chạy bằng CPU có thể chậm. [Thông tin model](https://ollama.com/library/gemma3:4b).

## 3 Cài Tailscale ngay trong VM

Nhờ người phụ trách mời email của bạn vào **cùng mạng Tailscale** với máy sử dụng model, rồi làm theo [hướng dẫn Tailscale Linux](https://tailscale.com/docs/install/linux):

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
```

Mở đường link đăng nhập mà lệnh in ra bằng trình duyệt bất kỳ, đăng nhập bằng email đã được mời. Nếu cần duyệt thiết bị, báo người phụ trách duyệt. Sau đó lấy IP:

```bash
tailscale ip -4
```

Ghi lại địa chỉ dạng `100.x.x.x`. Đây là **IP của Linux VM**, không phải IP của Windows chứa VM.

## 4 Cho phép kết nối tới Ollama

Sao chép cả khối, gồm cả dòng `EOF`. Khối này tạo file cấu hình riêng cho lần cài mới:

```bash
sudo mkdir -p /etc/systemd/system/ollama.service.d
sudo tee /etc/systemd/system/ollama.service.d/remote.conf > /dev/null <<'EOF'
[Service]
Environment="OLLAMA_HOST=0.0.0.0:11434"
Environment="OLLAMA_CONTEXT_LENGTH=4096"
Environment="OLLAMA_NUM_PARALLEL=1"
EOF
sudo systemctl daemon-reload
sudo systemctl restart ollama
systemctl is-active ollama
```

Kết quả cuối phải là `active`. Cấu hình này cho Ollama nhận kết nối qua các card mạng của VM. Giữ VM trong mạng tin cậy, không mở cổng `11434` ra Internet. [Cấu hình Ollama](https://docs.ollama.com/faq).

## 5 Kiểm tra và bàn giao

```bash
curl -fsS http://127.0.0.1:11434/v1/models
```

Kết quả phải có `gemma3:4b`. Gửi người phụ trách mẫu sau, thay IP bằng kết quả bước 3:

```text
Đã cài và hỏi thử Gemma thành công.
IP Tailscale của Linux VM: 100.x.x.x
Ollama URL: http://100.x.x.x:11434
Model: gemma3:4b
```

Giữ Windows chứa VM và Linux VM đang bật, không sleep. Người phụ trách sẽ thử kết nối từ máy họ và cấu hình backend. Nếu bị chặn, họ cần kiểm tra quyền Tailscale và firewall cổng `11434`; không tắt toàn bộ firewall để thử.

Nếu Ollama lỗi, lấy thông tin bằng lệnh sau và gửi kèm lỗi:

```bash
sudo journalctl -u ollama -n 30 --no-pager
```
