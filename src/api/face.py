"""Endpoint domain face: index bucket và search ảnh theo khuôn mặt.

Prefix /api được thêm ở api/__init__.py -> /api/face/...

Lưu ý bảo mật: credentials của bucket gửi qua form body (không qua query
string để không lọt vào log/URL), chỉ dùng trong request, không lưu lại.
"""
from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile

from schemas.face import FaceModelEnum, IndexResultModel, S3ConfigDto, SearchResultModel
from schemas.common import ErrorResponseModel
from service import face as face_service

# Response lỗi dùng chung cho Swagger
ERROR_RESPONSES = {
    400: {"model": ErrorResponseModel},
    500: {"model": ErrorResponseModel},
}

router = APIRouter(prefix="/face", tags=["face"])


@router.post("/index", response_model=IndexResultModel, responses=ERROR_RESPONSES)
async def index_endpoint(
    endpoint: str = Form(..., description="S3/MinIO endpoint, dạng domain:port"),
    access_key: str = Form(..., description="Access key (username)"),
    secret_key: str = Form(..., description="Secret key (password)"),
    bucket: str = Form(..., description="Tên bucket"),
    prefix: str = Form("", description="Chỉ index các object dưới prefix này (tuỳ chọn)"),
    model: FaceModelEnum = Form(
        FaceModelEnum.insightface, description="Model embedding khuôn mặt"
    ),
    secure: bool = Query(False, description="Dùng HTTPS khi kết nối bucket"),
):
    """
    Index toàn bộ ảnh trong bucket: detect mặt, tạo embedding, cache theo ETag.

    Chạy đồng bộ — bucket lớn sẽ mất thời gian (~0.3–1s/ảnh lần đầu);
    các lần sau chỉ xử lý ảnh mới/đã đổi nhờ cache.
    """
    cfg = S3ConfigDto(endpoint, access_key, secret_key, bucket, prefix, secure)
    try:
        return face_service.index_bucket(cfg, model)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Index failed: {e}")


@router.post("/search", response_model=SearchResultModel, responses=ERROR_RESPONSES)
async def search_endpoint(
    file: UploadFile = File(..., description="Ảnh mẫu chứa khuôn mặt cần tìm"),
    endpoint: str = Form(..., description="S3/MinIO endpoint, dạng domain:port"),
    access_key: str = Form(..., description="Access key (username)"),
    secret_key: str = Form(..., description="Secret key (password)"),
    bucket: str = Form(..., description="Tên bucket"),
    prefix: str = Form("", description="Prefix đã dùng lúc index (tuỳ chọn)"),
    model: FaceModelEnum = Form(
        FaceModelEnum.insightface, description="Model embedding — phải trùng lúc index"
    ),
    secure: bool = Query(False, description="Dùng HTTPS khi kết nối bucket"),
    threshold: float = Query(
        0.4, ge=0.0, le=1.0,
        description="Ngưỡng cosine similarity (gợi ý: insightface ~0.4, adaface ~0.3)",
    ),
):
    """
    Tìm các ảnh trong bucket có khuôn mặt của người trong ảnh mẫu.

    Bucket phải được index trước bằng `POST /api/face/index` với cùng
    cấu hình kết nối + model. Ảnh mẫu có nhiều mặt thì lấy mặt to nhất.
    """
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty file")

    cfg = S3ConfigDto(endpoint, access_key, secret_key, bucket, prefix, secure)
    try:
        return face_service.search_bucket(cfg, model, raw, threshold=threshold)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Search failed: {e}")
