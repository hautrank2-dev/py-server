"""Kiểu dữ liệu dùng chung cho mọi domain."""
from pydantic import BaseModel


class ErrorResponseModel(BaseModel):
    """Khuôn JSON trả về khi lỗi (khớp `HTTPException.detail`)."""
    detail: str
