"""Kiểu dữ liệu cho domain agent: RAG Studio lưu trong MongoDB.

Các thực thể (mỗi cái một collection):
- KnowledgeBase: kho tài liệu, cố định model embedding + cách chia chunk
- Document: một file đã upload vào kho; được xử lý nền (queued → processing → ready | error)
- Chunk: một đoạn của tài liệu kèm vector — đơn vị được truy xuất
- Agent: cấu hình một trợ lý: LLM, system prompt, các kho được phép đọc, tham số Retrieval
- Conversation / Message: lịch sử hỏi đáp với một agent (trang QA)

Quy ước đặt tên: mỗi type có suffix theo loại — Enum / Dto / Model / Type.
"""
from datetime import datetime
from enum import Enum
from typing import Literal, NamedTuple

import numpy as np
from pydantic import BaseModel, Field


class EmbeddingModelEnum(str, Enum):
    """Model embedding văn bản, chạy local bằng sentence-transformers."""
    bge_m3 = "bge-m3"      # BAAI/bge-m3: đa ngôn ngữ, 1024 chiều, ~2.3GB
    e5_small = "e5-small"  # intfloat/multilingual-e5-small: 384 chiều, ~470MB


class LlmProviderEnum(str, Enum):
    """Nhà cung cấp LLM — đều có endpoint tương thích OpenAI Chat Completions."""
    groq = "groq"
    gemini = "gemini"
    openrouter = "openrouter"
    ollama = "ollama"


class DocumentStatusEnum(str, Enum):
    """Vòng đời xử lý một tài liệu."""
    queued = "queued"          # đã lưu file, chờ tới lượt
    processing = "processing"  # đang tách chữ / chia chunk / embedding
    ready = "ready"            # đã có chunk + vector, tìm được
    error = "error"            # lỗi — xem field `error`


class VectorSearchModeEnum(str, Enum):
    """Cách tìm vector."""
    local = "local"  # tải vector về RAM (cache theo revision của kho) rồi numpy — mọi MongoDB
    atlas = "atlas"  # $vectorSearch của MongoDB Atlas — cần tạo Vector Search index


# ======================= Dto (dùng nội bộ service) =======================

class EmbeddingSpecDto(NamedTuple):
    """Cấu hình một model embedding."""
    repo: str            # repo Hugging Face
    dim: int             # số chiều vector
    query_prefix: str    # e5 được train với "query: " / "passage: "; bge-m3 không cần
    passage_prefix: str
    note: str


class LlmProviderSpecDto(NamedTuple):
    """Cấu hình mặc định một nhà cung cấp LLM."""
    base_url: str
    env_key: str | None  # tên biến môi trường chứa API key; None = không cần key
    default_model: str
    suggested_models: tuple[str, ...]
    note: str


class LlmTargetDto(NamedTuple):
    """Nhà cung cấp + model cụ thể sẽ gọi cho một lượt trả lời."""
    provider: LlmProviderEnum
    base_url: str
    api_key: str
    model: str


class SectionDto(NamedTuple):
    """Một khối chữ tách từ file: PDF tách theo trang, file khác là một khối."""
    page: int | None
    text: str


class ChunkDto(NamedTuple):
    """Một chunk vừa chia, chưa có vector."""
    page: int | None
    text: str


class KbIndexDto(NamedTuple):
    """Ma trận vector của một kho trong RAM (chế độ local)."""
    revision: int
    matrix: np.ndarray   # (n_chunks, dim), hàng i ↔ chunk_ids[i]
    chunk_ids: list      # ObjectId của chunk theo đúng thứ tự hàng


class PreparedTurnDto(NamedTuple):
    """Mọi thứ đã sẵn sàng cho một lượt trả lời, trước khi gọi LLM."""
    target: LlmTargetDto
    retrieval: "RetrievalModel | None"  # None nếu agent không gắn kho nào
    messages: list[dict]                # prompt đầy đủ gửi cho LLM
    temperature: float


# ======================= Cấu hình & tổng quan =======================

class EmbeddingInfoModel(BaseModel):
    name: EmbeddingModelEnum
    repo: str
    dim: int
    note: str
    loaded: bool  # đã nằm trong RAM chưa (chưa thì lần dùng đầu sẽ load / tải)


class LlmProviderInfoModel(BaseModel):
    name: LlmProviderEnum
    base_url: str
    default_model: str
    suggested_models: list[str]
    env_key: str | None
    configured: bool  # đã có API key trong môi trường chưa
    note: str


class DatabaseStatusModel(BaseModel):
    configured: bool               # có MONGODB_URI chưa
    connected: bool
    database: str
    mode: Literal["mongodb", "mongomock", "none"]
    vector_search: VectorSearchModeEnum
    error: str | None = None


class AgentConfigModel(BaseModel):
    """Thông tin tĩnh để client dựng form."""
    embeddings: list[EmbeddingInfoModel]
    providers: list[LlmProviderInfoModel]
    database: DatabaseStatusModel
    default_system_prompt: str
    max_files: int
    max_file_mb: int
    supported_exts: list[str]


class OverviewCountsModel(BaseModel):
    knowledge_bases: int
    documents: int
    documents_ready: int
    chunks: int
    agents: int
    conversations: int
    messages: int


class OverviewModel(BaseModel):
    database: DatabaseStatusModel
    counts: OverviewCountsModel | None  # None khi chưa kết nối được DB


# ======================= Knowledge base =======================

class KnowledgeBaseCreateModel(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str = Field("", max_length=2000)
    embedding_model: EmbeddingModelEnum = EmbeddingModelEnum.bge_m3
    chunk_size: int = Field(800, ge=200, le=4000)
    chunk_overlap: int = Field(150, ge=0, le=2000)


class KnowledgeBaseUpdateModel(BaseModel):
    """Đổi model embedding hoặc cách chia chunk → mọi tài liệu được xử lý lại."""
    name: str | None = Field(None, min_length=1, max_length=120)
    description: str | None = Field(None, max_length=2000)
    embedding_model: EmbeddingModelEnum | None = None
    chunk_size: int | None = Field(None, ge=200, le=4000)
    chunk_overlap: int | None = Field(None, ge=0, le=2000)


class KnowledgeBaseModel(BaseModel):
    id: str
    name: str
    description: str
    embedding_model: EmbeddingModelEnum
    chunk_size: int
    chunk_overlap: int
    revision: int           # tăng mỗi khi tập chunk thay đổi — dùng để làm mới cache vector
    n_documents: int
    n_ready: int
    n_chunks: int
    created_at: datetime
    updated_at: datetime


class KnowledgeBaseUpdateResultModel(BaseModel):
    knowledge_base: KnowledgeBaseModel
    reindexed: int          # số tài liệu được xếp hàng xử lý lại


# ======================= Document & chunk =======================

class DocumentModel(BaseModel):
    id: str
    kb_id: str
    filename: str
    ext: str
    size: int
    content_hash: str       # sha256 — upload trùng trong cùng kho bị bỏ qua
    status: DocumentStatusEnum
    error: str | None
    n_pages: int | None
    n_chars: int
    n_chunks: int
    # Tham số đã dùng để xử lý — lệch với kho nghĩa là cần xử lý lại
    embedding_model: EmbeddingModelEnum | None
    chunk_size: int | None
    chunk_overlap: int | None
    processing_ms: float | None
    created_at: datetime
    updated_at: datetime


class UploadSkipModel(BaseModel):
    filename: str
    reason: str


class UploadResultModel(BaseModel):
    documents: list[DocumentModel]   # đã nhận, đang chờ xử lý nền
    skipped: list[UploadSkipModel]


class ChunkInfoModel(BaseModel):
    id: str | None = None
    index: int
    page: int | None
    n_chars: int
    text: str


class DocumentChunksModel(BaseModel):
    document: DocumentModel
    chunks: list[ChunkInfoModel]


# ======================= Retrieval =======================

class SearchRequestModel(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    top_k: int = Field(5, ge=1, le=20)
    min_score: float = Field(0.0, ge=-1.0, le=1.0)


class ChunkHitModel(BaseModel):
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


class RetrievalModel(BaseModel):
    """Kết quả Retrieval trên một hoặc nhiều kho."""
    mode: VectorSearchModeEnum
    models: list[EmbeddingModelEnum]  # model embedding đã dùng (nhiều nếu các kho khác model)
    n_chunks: int           # số chunk đã so (local) — atlas không biết, trả 0
    embed_ms: float
    search_ms: float
    elapsed_ms: float
    hits: list[ChunkHitModel]


# ======================= Agent =======================

class AgentBaseModel(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    description: str = Field("", max_length=500)
    color: str = Field("sky", max_length=20)  # tên màu Tailwind cho avatar
    provider: LlmProviderEnum = LlmProviderEnum.groq
    model: str = Field("", max_length=200, description="Rỗng = model mặc định của provider")
    system_prompt: str = Field(..., min_length=1, max_length=20000)
    temperature: float = Field(0.2, ge=0.0, le=1.5)
    knowledge_base_ids: list[str] = Field(default_factory=list, max_length=20)
    top_k: int = Field(5, ge=1, le=20)
    min_score: float = Field(0.0, ge=-1.0, le=1.0)
    history_turns: int = Field(3, ge=0, le=10, description="Số cặp hỏi–đáp cũ gửi kèm")
    suggestions: list[str] = Field(default_factory=list, max_length=6)


class AgentCreateModel(AgentBaseModel):
    pass


class AgentUpdateModel(BaseModel):
    """Chỉ gửi field muốn đổi."""
    name: str | None = Field(None, min_length=1, max_length=80)
    description: str | None = Field(None, max_length=500)
    color: str | None = Field(None, max_length=20)
    provider: LlmProviderEnum | None = None
    model: str | None = Field(None, max_length=200)
    system_prompt: str | None = Field(None, min_length=1, max_length=20000)
    temperature: float | None = Field(None, ge=0.0, le=1.5)
    knowledge_base_ids: list[str] | None = Field(None, max_length=20)
    top_k: int | None = Field(None, ge=1, le=20)
    min_score: float | None = Field(None, ge=-1.0, le=1.0)
    history_turns: int | None = Field(None, ge=0, le=10)
    suggestions: list[str] | None = Field(None, max_length=6)


class AgentModel(AgentBaseModel):
    id: str
    n_conversations: int
    created_at: datetime
    updated_at: datetime


class AskRequestModel(BaseModel):
    """Hỏi một câu, không lưu hội thoại — dùng để tích hợp agent vào ứng dụng khác."""
    question: str = Field(..., min_length=1, max_length=4000)
    history: list["ChatMessageInModel"] = Field(default_factory=list, max_length=20)


class AskResultModel(BaseModel):
    answer: str
    provider: LlmProviderEnum
    model: str
    sources: list[ChunkHitModel]
    retrieval_ms: float
    llm_ms: float


# ======================= Conversation & message =======================

class ChatMessageInModel(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., max_length=20000)


class ConversationCreateModel(BaseModel):
    agent_id: str
    title: str = Field("", max_length=200)


class ConversationUpdateModel(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)


class ConversationModel(BaseModel):
    id: str
    agent_id: str
    agent_name: str
    title: str
    n_messages: int
    created_at: datetime
    updated_at: datetime


class MessageMetaModel(BaseModel):
    """Thông tin kỹ thuật của một câu trả lời — để học / debug."""
    provider: LlmProviderEnum | None = None
    model: str | None = None
    retrieval: RetrievalModel | None = None
    prompt: list[dict] = Field(default_factory=list)  # đúng các message đã gửi cho LLM
    llm_ms: float | None = None
    temperature: float | None = None


class MessageModel(BaseModel):
    id: str
    conversation_id: str
    role: Literal["user", "assistant"]
    content: str
    status: Literal["done", "error", "stopped"]
    error: str | None = None
    meta: MessageMetaModel | None = None
    created_at: datetime


class ConversationDetailModel(BaseModel):
    conversation: ConversationModel
    messages: list[MessageModel]


class MessageCreateModel(BaseModel):
    content: str = Field(..., min_length=1, max_length=4000)


# ======================= Lab =======================

class ChunkPreviewModel(BaseModel):
    """Thử chia chunk một file mà không lưu."""
    filename: str
    n_pages: int | None
    n_chars: int
    chunk_size: int
    chunk_overlap: int
    chunks: list[ChunkInfoModel]


class EmbedRequestModel(BaseModel):
    texts: list[str] = Field(..., min_length=1, max_length=8)
    model: EmbeddingModelEnum = EmbeddingModelEnum.bge_m3
    kind: Literal["query", "passage"] = "query"


class EmbedVectorModel(BaseModel):
    text: str
    input: str           # chuỗi thật sự đưa vào model (đã thêm prefix nếu có)
    tokens: list[str]    # tối đa 128 token đầu
    n_tokens: int
    norm: float
    vector: list[float]


class EmbedResultModel(BaseModel):
    model: EmbeddingModelEnum
    dim: int
    elapsed_ms: float
    vectors: list[EmbedVectorModel]
    similarity: list[list[float]]


AskRequestModel.model_rebuild()
