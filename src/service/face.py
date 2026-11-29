"""Nghiệp vụ face search: index ảnh trong S3/MinIO bucket và tìm ảnh theo khuôn mặt.

Pipeline: detect mặt (SCRFD của InsightFace) → embedding 512 chiều
(ArcFace buffalo_l hoặc AdaFace IR-101 từ Hugging Face) → so cosine similarity.

- Index (chậm, làm 1 lần): mỗi ảnh trong bucket được detect mọi khuôn mặt,
  mỗi mặt tạo 1 vector; embedding cache theo ETag trong `cache/` ở gốc project,
  tách riêng theo (endpoint, bucket, prefix, model). Ảnh không đổi thì lần
  index sau dùng lại cache, chỉ xử lý ảnh mới/đã sửa.
- Search (nhanh): ảnh mẫu → 1 vector → so với toàn bộ vector đã index.

Model được load lười (lần gọi đầu tiên) và giữ trong RAM cho các request sau.
"""
import hashlib
import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from minio import Minio

from schemas.face import (
    FaceMatchModel,
    FaceModelEnum,
    IndexResultModel,
    S3ConfigDto,
    SearchResultModel,
)

# Repo Hugging Face của model AdaFace IR-101 (CVLFace, train trên WebFace12M)
ADAFACE_REPO = "minchul/cvlface_adaface_ir101_webface12m"

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}

# Cache embedding + ảnh tải về, nằm ở gốc project: py-server/cache/
CACHE_ROOT = Path(__file__).resolve().parents[2] / "cache"

# Model giữ trong RAM sau lần load đầu (mỗi worker một bản)
_face_app: Any = None  # InsightFace FaceAnalysis: detector SCRFD + ArcFace
_adaface: Any = None   # tuple (torch, model AdaFace)


# ======================= Load model =======================

def _get_face_app():
    """Load InsightFace buffalo_l (detect SCRFD + embedding ArcFace), cache trong RAM.

    Lần đầu tự tải model (~300MB) về `~/.insightface`.
    """
    global _face_app
    if _face_app is None:
        from insightface.app import FaceAnalysis

        _face_app = FaceAnalysis(name="buffalo_l", providers=["CPUExecutionProvider"])
        _face_app.prepare(ctx_id=0, det_size=(640, 640))
    return _face_app


def _get_adaface():
    """Load model AdaFace IR-101 từ Hugging Face, cache trong RAM.

    Code của CVLFace: import package `models` nằm trong repo, đọc
    'pretrained_model/model.yaml' theo đường dẫn tương đối, và wrapper
    __init__ TỰ nạp trọng số từ pretrained_model/model.pt. Vì vậy phải:
    tải cả repo, thêm vào sys.path, đứng cwd tại repo trong lúc load, và
    khởi tạo class trực tiếp (không qua AutoModel.from_pretrained — không
    tương thích với bộ máy load của transformers >= 5).
    """
    global _adaface
    if _adaface is None:
        import os
        import sys

        import torch
        from huggingface_hub import snapshot_download
        from transformers import AutoConfig
        from transformers.dynamic_module_utils import get_class_from_dynamic_module

        local_dir = snapshot_download(ADAFACE_REPO)
        if local_dir not in sys.path:
            sys.path.insert(0, local_dir)
        cwd = os.getcwd()
        os.chdir(local_dir)
        try:
            config = AutoConfig.from_pretrained(local_dir, trust_remote_code=True)
            cls = get_class_from_dynamic_module(config.auto_map["AutoModel"], local_dir)
            model = cls(config)
        finally:
            os.chdir(cwd)
        model.eval()
        _adaface = (torch, model)
    return _adaface


# ======================= Embedding =======================

def _adaface_embed_crops(crops_bgr: list[np.ndarray]) -> list[np.ndarray]:
    """Tạo embedding AdaFace cho các mặt đã align 112x112 (BGR), L2-normalized."""
    torch, model = _get_adaface()
    out: list[np.ndarray] = []
    with torch.no_grad():
        for crop in crops_bgr:
            rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
            t = torch.from_numpy(rgb).permute(2, 0, 1).unsqueeze(0)
            t = (t - 0.5) / 0.5  # normalize mean/std [0.5, 0.5, 0.5]
            emb = model(t)
            if isinstance(emb, (tuple, list)):
                emb = emb[0]
            v = emb.squeeze(0).numpy().astype(np.float32)
            v /= np.linalg.norm(v) + 1e-9
            out.append(v)
    return out


def _embed_faces(img_bgr: np.ndarray, model: FaceModelEnum) -> list[dict]:
    """Detect mọi khuôn mặt trong ảnh, trả về [{"embedding": np.ndarray, "area": float}]."""
    faces = _get_face_app().get(img_bgr)
    if not faces:
        return []

    results: list[dict] = []
    if model == FaceModelEnum.insightface:
        for f in faces:
            if f.normed_embedding is None:
                continue
            area = (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1])
            results.append(
                {"embedding": f.normed_embedding.astype(np.float32), "area": float(area)}
            )
    else:  # adaface: align 112x112 từ keypoints rồi cho qua model HF
        from insightface.utils import face_align

        crops, areas = [], []
        for f in faces:
            crops.append(face_align.norm_crop(img_bgr, landmark=f.kps, image_size=112))
            areas.append(float((f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1])))
        for emb, area in zip(_adaface_embed_crops(crops), areas):
            results.append({"embedding": emb, "area": area})
    return results


# ======================= S3/MinIO helpers =======================

def _make_client(cfg: S3ConfigDto) -> Minio:
    """Tạo MinIO client từ cấu hình (bỏ scheme thừa trong endpoint nếu có)."""
    endpoint = cfg.endpoint.strip().replace("http://", "").replace("https://", "").rstrip("/")
    return Minio(
        endpoint,
        access_key=cfg.access_key.strip(),
        secret_key=cfg.secret_key.strip(),
        secure=cfg.secure,
    )


def _cache_dir(cfg: S3ConfigDto, model: FaceModelEnum) -> Path:
    """Thư mục cache riêng cho mỗi (endpoint, bucket, prefix, model)."""
    key = hashlib.sha1(
        f"{cfg.endpoint}/{cfg.bucket}/{cfg.prefix}/{model.value}".encode()
    ).hexdigest()[:16]
    d = CACHE_ROOT / key
    d.mkdir(parents=True, exist_ok=True)
    return d


# ======================= Index =======================

def index_bucket(cfg: S3ConfigDto, model: FaceModelEnum) -> IndexResultModel:
    """
    Index toàn bộ ảnh trong bucket: tải về, detect mặt, tạo embedding, cache theo ETag.

    Args:
        cfg (S3ConfigDto): thông tin kết nối bucket
        model (FaceModelEnum): model embedding (insightface | adaface)

    Returns:
        IndexResultModel: thống kê số ảnh / số khuôn mặt đã index

    Raises:
        ValueError: không kết nối được bucket, hoặc bucket không có ảnh
    """
    try:
        client = _make_client(cfg)
        objects = list(
            client.list_objects(cfg.bucket, prefix=cfg.prefix or None, recursive=True)
        )
    except Exception as e:
        raise ValueError(f"Cannot connect to bucket: {e}")

    images = [o for o in objects if Path(o.object_name).suffix.lower() in IMAGE_EXTS]
    if not images:
        raise ValueError("Bucket has no image files (jpg/png/bmp/webp)")

    cache = _cache_dir(cfg, model)
    meta_path = cache / "index.json"
    old_items: dict = {}
    if meta_path.exists():
        old_items = json.loads(meta_path.read_text(encoding="utf-8")).get("items", {})

    items: dict = {}  # object_name -> {"etag", "local", "embeddings"}
    n_faces = 0

    for obj in images:
        name, etag = obj.object_name, obj.etag
        local = cache / hashlib.sha1(name.encode()).hexdigest()[:16]
        local = local.with_suffix(Path(name).suffix.lower())

        cached = old_items.get(name)
        if cached and cached["etag"] == etag and Path(cached["local"]).exists():
            items[name] = cached  # ảnh chưa đổi -> dùng lại embedding cũ
            n_faces += len(cached["embeddings"])
            continue

        try:
            client.fget_object(cfg.bucket, name, str(local))
            img = cv2.imread(str(local))
            if img is None:
                continue
            faces = _embed_faces(img, model)
        except Exception:
            continue  # ảnh hỏng / tải lỗi: bỏ qua, không làm hỏng cả batch

        items[name] = {
            "etag": etag,
            "local": str(local),
            "embeddings": [f["embedding"].tolist() for f in faces],
        }
        n_faces += len(faces)

    meta_path.write_text(json.dumps({"model": model.value, "items": items}),
                         encoding="utf-8")

    return IndexResultModel(
        model=model,
        n_images=len(items),
        n_images_with_face=sum(1 for v in items.values() if v["embeddings"]),
        n_faces=n_faces,
    )


# ======================= Search =======================

def search_bucket(
    cfg: S3ConfigDto,
    model: FaceModelEnum,
    sample_bytes: bytes,
    threshold: float = 0.4,
) -> SearchResultModel:
    """
    Tìm các ảnh trong bucket có khuôn mặt của người trong ảnh mẫu.

    Bucket phải được index trước (gọi `index_bucket` với cùng cấu hình + model).
    Nếu ảnh mẫu có nhiều mặt, lấy mặt có diện tích lớn nhất.

    Args:
        cfg (S3ConfigDto): thông tin kết nối bucket (phải trùng lúc index)
        model (FaceModelEnum): model embedding (phải trùng lúc index)
        sample_bytes (bytes): dữ liệu ảnh mẫu
        threshold (float): ngưỡng cosine similarity (gợi ý: insightface ~0.4, adaface ~0.3)

    Returns:
        SearchResultModel: danh sách ảnh khớp kèm score + presigned URL, giảm dần theo score

    Raises:
        ValueError: bucket chưa index, ảnh mẫu không hợp lệ hoặc không có khuôn mặt
    """
    meta_path = _cache_dir(cfg, model) / "index.json"
    if not meta_path.exists():
        raise ValueError(
            "Bucket not indexed yet. Call POST /api/face/index with the same "
            "connection config and model first."
        )
    items: dict = json.loads(meta_path.read_text(encoding="utf-8")).get("items", {})

    arr = np.frombuffer(sample_bytes, dtype=np.uint8)
    img_bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img_bgr is None:
        raise ValueError("Invalid or unsupported image file")

    faces = _embed_faces(img_bgr, model)
    if not faces:
        raise ValueError("No face found in the sample image")
    faces.sort(key=lambda f: f["area"], reverse=True)
    query: np.ndarray = faces[0]["embedding"]

    scored: list[tuple[str, float]] = []
    for name, item in items.items():
        best = 0.0
        for emb in item["embeddings"]:
            sim = float(np.dot(query, np.asarray(emb, dtype=np.float32)))
            best = max(best, sim)
        if best >= threshold:
            scored.append((name, best))
    scored.sort(key=lambda r: r[1], reverse=True)

    client = _make_client(cfg)
    matches = [
        FaceMatchModel(
            object_name=name,
            score=round(score, 4),
            url=client.presigned_get_object(
                cfg.bucket, name, expires=timedelta(hours=1)
            ),
        )
        for name, score in scored
    ]

    return SearchResultModel(
        model=model,
        threshold=threshold,
        n_matches=len(matches),
        matches=matches,
    )
