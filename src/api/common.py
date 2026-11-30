"""Tiện ích dùng chung cho các router: response lỗi cho Swagger, header tải file, đọc upload."""
import os
import re
import unicodedata
from urllib import parse

from fastapi import HTTPException
from starlette.datastructures import UploadFile

from schemas.common import ErrorResponseModel

# Giới hạn mỗi file upload; đổi qua env MAX_UPLOAD_MB
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "15"))
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024

# Response lỗi dùng chung cho Swagger
ERROR_RESPONSES = {
    400: {"model": ErrorResponseModel},
    413: {"model": ErrorResponseModel},
    500: {"model": ErrorResponseModel},
}

_NON_ASCII_SAFE = re.compile(r"[^A-Za-z0-9_\- ]+")


def _ascii_part(text: str) -> str:
    """Bỏ dấu, ký tự lạ thành `_` — vd `Ảnh đẹp` -> `Anh dep`."""
    text = text.replace("đ", "d").replace("Đ", "D")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return _NON_ASCII_SAFE.sub("_", text).strip(" _")


def attachment_headers(filename: str) -> dict[str, str]:
    """
    Header `Content-Disposition: attachment` an toàn cho mọi tên file (kể cả tiếng Việt).

    Header HTTP chỉ chứa được latin-1, nên gửi 2 dạng theo RFC 6266:
    `filename="anh.png"` (ASCII, cho client cũ) và `filename*=UTF-8''%E1%BA%A3nh.png` (tên thật).
    """
    stem, dot, ext = filename.rpartition(".")
    if not dot:
        stem, ext = filename, ""
    fallback = _ascii_part(stem) or "download"
    if _ascii_part(ext):
        fallback = f"{fallback}.{_ascii_part(ext)}"
    encoded = parse.quote(filename, safe="")
    return {
        "Content-Disposition": f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{encoded}"
    }


async def read_upload(upload: UploadFile, key: str | None = None) -> bytes:
    """
    Đọc nội dung file upload, chặn file rỗng hoặc lớn hơn MAX_UPLOAD_BYTES.

    Args:
        upload: file từ form
        key: tên field (để message lỗi chỉ rõ file nào khi upload nhiều file)

    Raises:
        HTTPException: 400 nếu file rỗng, 413 nếu quá lớn.
    """
    prefix = f"[{key}] " if key else ""
    too_large = HTTPException(
        status_code=413, detail=f"{prefix}File too large (max {MAX_UPLOAD_MB} MB)"
    )
    if upload.size is not None and upload.size > MAX_UPLOAD_BYTES:
        raise too_large

    raw = await upload.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        raise too_large
    if not raw:
        detail = f"Empty file for key '{key}'" if key else "Empty file"
        raise HTTPException(status_code=400, detail=detail)
    return raw
