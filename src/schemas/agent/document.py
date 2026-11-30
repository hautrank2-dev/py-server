"""Tài liệu đã upload vào kho và các chunk của nó."""
from datetime import datetime

from pydantic import BaseModel

from schemas.agent.enums import AgentDocumentStatusEnum, AgentEmbeddingModelEnum


class AgentDocumentModel(BaseModel):
    id: str
    kb_id: str
    filename: str
    ext: str
    size: int
    content_hash: str       # sha256 — upload trùng trong cùng kho bị bỏ qua
    status: AgentDocumentStatusEnum
    error: str | None
    n_pages: int | None
    n_chars: int
    n_chunks: int
    # Tham số đã dùng để xử lý — lệch với kho nghĩa là cần xử lý lại
    embedding_model: AgentEmbeddingModelEnum | None
    chunk_size: int | None
    chunk_overlap: int | None
    processing_ms: float | None
    created_at: datetime
    updated_at: datetime


class AgentUploadSkipModel(BaseModel):
    filename: str
    reason: str


class AgentUploadResultModel(BaseModel):
    documents: list[AgentDocumentModel]   # đã nhận, đang chờ xử lý nền
    skipped: list[AgentUploadSkipModel]


class AgentChunkInfoModel(BaseModel):
    id: str | None = None
    index: int
    page: int | None
    n_chars: int
    text: str


class AgentDocumentChunksModel(BaseModel):
    document: AgentDocumentModel
    chunks: list[AgentChunkInfoModel]
