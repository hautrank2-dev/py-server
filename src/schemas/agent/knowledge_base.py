"""Knowledge base: kho tài liệu, cố định model embedding + cách chia chunk."""
from datetime import datetime

from pydantic import BaseModel, Field

from schemas.agent.enums import AgentEmbeddingModelEnum


class AgentKnowledgeBaseCreateModel(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str = Field("", max_length=2000)
    embedding_model: AgentEmbeddingModelEnum = AgentEmbeddingModelEnum.bge_base_en
    chunk_size: int = Field(800, ge=200, le=4000)
    chunk_overlap: int = Field(150, ge=0, le=2000)


class AgentKnowledgeBaseUpdateModel(BaseModel):
    """Đổi model embedding hoặc cách chia chunk → mọi tài liệu được xử lý lại."""
    name: str | None = Field(None, min_length=1, max_length=120)
    description: str | None = Field(None, max_length=2000)
    embedding_model: AgentEmbeddingModelEnum | None = None
    chunk_size: int | None = Field(None, ge=200, le=4000)
    chunk_overlap: int | None = Field(None, ge=0, le=2000)


class AgentKnowledgeBaseModel(BaseModel):
    id: str
    name: str
    description: str
    embedding_model: AgentEmbeddingModelEnum
    chunk_size: int
    chunk_overlap: int
    revision: int           # tăng mỗi khi tập chunk thay đổi — dùng để làm mới cache vector
    n_documents: int
    n_ready: int
    n_chunks: int
    created_at: datetime
    updated_at: datetime


class AgentKnowledgeBaseUpdateResultModel(BaseModel):
    knowledge_base: AgentKnowledgeBaseModel
    reindexed: int          # số tài liệu được xếp hàng xử lý lại
