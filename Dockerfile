# syntax=docker/dockerfile:1
# ---- Base ----
# Dùng Python 3.12 ổn định (không dùng 3.14 vì nhiều wheel chưa hỗ trợ đầy đủ).
FROM python:3.12-slim

# Biến môi trường cho Python & vị trí lưu model rembg
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    U2NET_HOME=/models/u2net

WORKDIR /app

# Thư viện hệ thống onnxruntime / numba cần (OpenMP runtime)
RUN apt-get update && apt-get install -y --no-install-recommends \
        libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# Tải sẵn model u2net (~176MB) vào image để request đầu tiên không phải chờ tải.
# Đặt TRƯỚC bước cài dependencies: đổi requirements.txt không làm tải lại model.
# --checksum: build fail nếu file tải về khác bản gốc (khớp md5 rembg tự kiểm tra).
ADD --checksum=sha256:8d10d2f3bb75ae3b6d527c77944fc5e7dcd94b29809d47a739a7a728a912b491 \
    https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net.onnx /models/u2net/u2net.onnx

# Cài dependencies trước khi copy code (tận dụng cache layer khi code thay đổi).
# Cache mount giữ các wheel đã tải giữa các lần build -> đổi requirements.txt chỉ tải gói mới.
# torch/torchvision cài từ index CPU của PyTorch TRƯỚC requirements.txt —
# nếu để pip tự cài từ PyPI trên Linux sẽ kéo bản CUDA (~vài GB không cần).
COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu \
    && pip install -r requirements.txt

# Tải sẵn model face: InsightFace buffalo_l (~300MB) + AdaFace IR-101 (~360MB)
RUN python -c "from insightface.app import FaceAnalysis; FaceAnalysis(name='buffalo_l', providers=['CPUExecutionProvider'])" \
    && python -c "from huggingface_hub import snapshot_download; snapshot_download('minchul/cvlface_adaface_ir101_webface12m')"

# Copy source code
COPY . .

EXPOSE 8000

# Chạy server. --app-dir src để code trong src/ import được (from api..., from service...).
# Mặc định 1 worker vì mỗi worker load 1 bản model vào RAM (~200MB).
CMD ["uvicorn", "main:app", "--app-dir", "src", "--host", "0.0.0.0", "--port", "8000"]
