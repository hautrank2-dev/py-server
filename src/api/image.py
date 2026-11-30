"""Endpoint domain image; prefix /api được thêm ở api/__init__.py -> /api/image/..."""
import asyncio
import logging
import os
import re
import zipfile
from io import BytesIO

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile, concurrency
from fastapi.responses import StreamingResponse
from starlette.datastructures import UploadFile as StarletteUploadFile

from api import common
from service import image as image_service
from schemas.image import ImageFormatEnum

logger = logging.getLogger(__name__)

# Số file tối đa trong một request remove-bg; đổi qua env MAX_UPLOAD_FILES
MAX_FILES = int(os.getenv("MAX_UPLOAD_FILES", "20"))

# Số ảnh được xoá nền song song trên toàn server (mỗi lượt ăn nhiều CPU/RAM).
# Request vượt quá sẽ chờ trong event loop — không chiếm thread của threadpool.
REMBG_CONCURRENCY = int(os.getenv("REMBG_CONCURRENCY", "1"))
_rembg_slots = asyncio.Semaphore(REMBG_CONCURRENCY)

# Ký tự không hợp lệ trong tên entry ZIP (chặn cả "../" khi giải nén)
_UNSAFE_ZIP_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')

# Body của remove-bg là các field tên tuỳ ý nên FastAPI không tự sinh được schema;
# mô tả tay để Swagger (/docs) có ô chọn file và "Try it out" dùng được.
# Swagger UI chỉ vẽ ô chọn file cho item của mảng khi dùng `format: binary`
# (với `contentMediaType` nó hiện ô nhập chuỗi).
_BINARY_SCHEMA = {"type": "string", "contentMediaType": "application/octet-stream"}
REMOVE_BG_OPENAPI = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "properties": {
                        "images": {
                            "type": "array",
                            "items": {"type": "string", "format": "binary"},
                            "description": (
                                "Ảnh nguồn. Field name (key) là tên ảnh trong ZIP: "
                                "client gửi `avatar1=@a.jpg`, `avatar2=@b.jpg`… "
                                "Trên Swagger chọn ảnh ở đây -> images.png, images_1.png…"
                            ),
                        }
                    },
                    "additionalProperties": _BINARY_SCHEMA,
                }
            }
        },
    }
}

router = APIRouter(prefix="/image", tags=["image"])


@router.post("/convert", responses=common.ERROR_RESPONSES)
async def convert_endpoint(
    file: UploadFile = File(..., description="Ảnh nguồn"),
    ext: ImageFormatEnum = Form(
        ..., description="Định dạng đầu ra (không phân biệt hoa/thường)"
    ),
    quality: int = Form(
        90, ge=1, le=100, description="Chất lượng cho JPEG/WEBP (1–100)"
    ),
):
    """Đổi định dạng ảnh sang jpg/png/webp/bmp/tiff."""
    raw = await common.read_upload(file)

    try:
        # Pillow chạy đồng bộ -> đưa ra threadpool để không chặn event loop
        result = await concurrency.run_in_threadpool(
            image_service.convert_img,
            raw,
            ext.value,
            filename=file.filename or "image",
            quality=quality,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception:
        logger.exception("Convert failed (file=%r, ext=%s)", file.filename, ext.value)
        raise HTTPException(status_code=500, detail="Convert failed")

    return StreamingResponse(
        result.buffer,
        media_type=result.content_type,
        headers=common.attachment_headers(result.filename),
    )


def _zip_entry_name(key: str, used_names: set[str]) -> str:
    """Tên file trong ZIP lấy theo key; bỏ ký tự nguy hiểm và tránh trùng tên."""
    base = _UNSAFE_ZIP_CHARS.sub("_", key).strip(" .") or "image"
    name, i = f"{base}.png", 1
    while name in used_names:
        name = f"{base}_{i}.png"
        i += 1
    used_names.add(name)
    return name


@router.post(
    "/remove-bg", responses=common.ERROR_RESPONSES, openapi_extra=REMOVE_BG_OPENAPI
)
async def remove_bg_endpoint(request: Request, crop: bool = False):
    """
    Xoá nền một hoặc nhiều ảnh, trả về file ZIP.

    Query param:
        crop (bool): cắt sát chủ thể (bỏ viền trong suốt). Mặc định false.
    Body: multipart/form-data, mỗi phần là { key: <tên>, file: <ảnh> }.
    Response: file ZIP, mỗi ảnh đã xoá nền được đặt tên "<key>.png".
    """
    zip_buf = BytesIO()

    # `async with` để Starlette đóng/xoá file tạm của form khi xong
    async with request.form(max_files=MAX_FILES) as form:
        # Chỉ lấy các phần là file; key chính là field name trong FormData.
        files = [
            (key, value)
            for key, value in form.multi_items()
            if isinstance(value, StarletteUploadFile)
        ]
        if not files:
            raise HTTPException(status_code=400, detail="No files uploaded")

        used_names: set[str] = set()
        with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for key, upload in files:
                raw = await common.read_upload(upload, key)
                try:
                    async with _rembg_slots:
                        result = await concurrency.run_in_threadpool(
                            image_service.remove_bg, raw, filename=key, crop=crop
                        )
                except ValueError as ve:
                    raise HTTPException(status_code=400, detail=f"[{key}] {ve}")
                except Exception:
                    logger.exception("Remove background failed (key=%r)", key)
                    raise HTTPException(
                        status_code=500, detail=f"[{key}] Remove background failed"
                    )

                zf.writestr(_zip_entry_name(key, used_names), result.buffer.getvalue())

    zip_buf.seek(0)
    return StreamingResponse(
        zip_buf,
        media_type="application/zip",
        headers=common.attachment_headers("avatars-nobg.zip"),
    )
