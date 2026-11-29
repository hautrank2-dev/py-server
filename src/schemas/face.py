"""Kiểu dữ liệu cho domain face: cấu hình S3/MinIO, kết quả index & search.

Quy ước đặt tên: mỗi type có suffix theo loại — Enum / Dto / Model / Type.
"""
from enum import Enum
from typing import NamedTuple

from pydantic import BaseModel


class FaceModelEnum(str, Enum):
    """Model embedding khuôn mặt hợp lệ cho index/search."""
    insightface = "insightface"  # ArcFace buffalo_l (ONNX, nhanh, ngưỡng ~0.4)
    adaface = "adaface"          # AdaFace IR-101 từ Hugging Face (ngưỡng ~0.3)


class S3ConfigDto(NamedTuple):
    """Thông tin kết nối một S3/MinIO bucket."""
    endpoint: str
    access_key: str
    secret_key: str
    bucket: str
    prefix: str = ""
    secure: bool = False


class IndexResultModel(BaseModel):
    """Kết quả sau khi index một bucket."""
    model: FaceModelEnum
    n_images: int             # tổng số ảnh trong bucket/prefix
    n_images_with_face: int   # số ảnh có ít nhất 1 khuôn mặt
    n_faces: int              # tổng số khuôn mặt đã index


class FaceMatchModel(BaseModel):
    """Một ảnh khớp với khuôn mặt cần tìm."""
    object_name: str  # key của ảnh trong bucket
    score: float      # cosine similarity cao nhất trong ảnh (0–1)
    url: str          # presigned GET URL để xem/tải ảnh (hết hạn sau 1 giờ)


class SearchResultModel(BaseModel):
    """Kết quả search: danh sách ảnh khớp, sắp xếp theo score giảm dần."""
    model: FaceModelEnum
    threshold: float
    n_matches: int
    matches: list[FaceMatchModel]
