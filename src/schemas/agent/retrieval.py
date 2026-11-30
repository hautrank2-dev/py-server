"""Retrieval: tìm chunk gần nghĩa nhất với câu hỏi."""
from pydantic import BaseModel, Field

from schemas.agent.enums import AgentEmbeddingModelEnum, AgentVectorSearchModeEnum


class AgentSearchRequestModel(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    top_k: int = Field(5, ge=1, le=20)
    min_score: float = Field(0.0, ge=-1.0, le=1.0)


class AgentChunkHitModel(BaseModel):
    rank: int
    kb_id: str
    kb_name: str
    document_id: str
    filename: str
    chunk_id: str
    chunk_index: int
    page: int | None
    text: str
    score: float            # cosine similarity


class AgentRetrievalModel(BaseModel):
    """Kết quả Retrieval trên một hoặc nhiều kho."""
    mode: AgentVectorSearchModeEnum
    models: list[AgentEmbeddingModelEnum]  # model embedding đã dùng (nhiều nếu các kho khác model)
    n_chunks: int           # số chunk đã so (local) — atlas không biết, trả 0
    embed_ms: float
    search_ms: float
    elapsed_ms: float
    hits: list[AgentChunkHitModel]
