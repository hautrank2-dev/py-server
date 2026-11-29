# -*- coding: utf-8 -*-
"""Seed dữ liệu test face search từ dataset Hugging Face `logasja/lfw`.

Chọn N_PEOPLE người có nhiều ảnh nhất (mỗi người PER_PERSON ảnh — mục tiêu
search) + N_NOISE người khác mỗi người 1 ảnh (nhiễu), xuất ra OUT_DIR rồi
upload lên MinIO nếu server đang chạy.

Chạy:
    .venv/Scripts/python.exe scripts/seed_lfw.py

Lần đầu sẽ tải dataset (~180MB) về cache Hugging Face.
"""
from collections import Counter
from pathlib import Path

from datasets import load_dataset
from minio import Minio

# ----- Cấu hình: sửa cho khớp bucket test của bạn -----
N_PEOPLE = 10      # số người làm mục tiêu search
PER_PERSON = 20   # số ảnh mỗi người
N_NOISE = 10      # số ảnh nhiễu (mỗi ảnh một người khác nhau)
OUT_DIR = Path(__file__).resolve().parents[1] / "lfw-test-data"

MINIO_ENDPOINT = "100.118.146.20:9000"  # VM qua Tailscale
MINIO_ACCESS_KEY = "hautrank2"  # <- sửa theo MINIO_ROOT_USER bạn đặt trên VM
MINIO_SECRET_KEY = "hantrank2@"  # <- sửa theo MINIO_ROOT_PASSWORD bạn đặt trên VM
MINIO_BUCKET = "photos"
MINIO_SECURE = False


def export_images() -> list[Path]:
    """Tải dataset, chọn ảnh, lưu vào OUT_DIR. Trả về danh sách file đã lưu."""
    print("Đang tải dataset logasja/lfw (lần đầu ~180MB)...")
    ds = load_dataset("logasja/lfw", split="train")
    names = ds.features["label"].names

    counts = Counter(ds["label"])
    top_labels = [label for label, _ in counts.most_common(N_PEOPLE)]
    print("Người được chọn làm mục tiêu:")
    for label in top_labels:
        print(f"  - {names[label]} ({counts[label]} ảnh)")

    OUT_DIR.mkdir(exist_ok=True)
    saved: list[Path] = []
    per_label: Counter = Counter()
    noise_used: set[int] = set()

    for row in ds:
        label, image = row["label"], row["image"]

        if label in top_labels and per_label[label] < PER_PERSON:
            per_label[label] += 1
            path = OUT_DIR / f"{names[label]}_{per_label[label]:02d}.jpg"
        elif label not in top_labels and label not in noise_used and len(noise_used) < N_NOISE:
            noise_used.add(label)
            path = OUT_DIR / f"noise_{names[label]}.jpg"
        else:
            continue

        image.save(path, format="JPEG", quality=92)
        saved.append(path)

        done_targets = all(per_label[l] >= PER_PERSON for l in top_labels)
        if done_targets and len(noise_used) >= N_NOISE:
            break

    print(f"Đã lưu {len(saved)} ảnh vào {OUT_DIR}")
    return saved


def upload_to_minio(files: list[Path]) -> None:
    """Upload các file lên bucket MinIO; bỏ qua (kèm hướng dẫn) nếu server chưa chạy."""
    client = Minio(MINIO_ENDPOINT, access_key=MINIO_ACCESS_KEY,
                   secret_key=MINIO_SECRET_KEY, secure=MINIO_SECURE)
    try:
        if not client.bucket_exists(MINIO_BUCKET):
            client.make_bucket(MINIO_BUCKET)
            print(f"Đã tạo bucket '{MINIO_BUCKET}'")
    except Exception as e:
        print(f"\nKhông kết nối được MinIO tại {MINIO_ENDPOINT}: {e}")
        print("Khởi động MinIO bằng Docker rồi chạy lại script:")
        print("  docker run -d --name minio-test -p 9000:9000 -p 9001:9001 "
              'minio/minio server /data --console-address ":9001"')
        return

    for path in files:
        client.fput_object(MINIO_BUCKET, path.name, str(path))
    print(f"Đã upload {len(files)} ảnh lên bucket '{MINIO_BUCKET}'. Sẵn sàng test!")


if __name__ == "__main__":
    upload_to_minio(export_images())
