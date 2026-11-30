"""Enum của domain agent."""
from enum import Enum


class AgentEmbeddingModelEnum(str, Enum):
    """Model embedding văn bản, chạy local bằng sentence-transformers."""
    bge_base_en = "bge-base-en"  # BAAI/bge-base-en-v1.5: tiếng Anh, 768 chiều, ~440MB
    minilm = "minilm"            # all-MiniLM-L6-v2: tiếng Anh, 384 chiều, ~90MB


class AgentLlmProviderEnum(str, Enum):
    """Nhà cung cấp LLM — đều có endpoint tương thích OpenAI Chat Completions."""
    groq = "groq"
    gemini = "gemini"
    openrouter = "openrouter"
    ollama = "ollama"


class AgentDocumentStatusEnum(str, Enum):
    """Vòng đời xử lý một tài liệu."""
    queued = "queued"          # đã lưu file, chờ tới lượt
    processing = "processing"  # đang tách chữ / chia chunk / embedding
    ready = "ready"            # đã có chunk + vector, tìm được
    error = "error"            # lỗi — xem field `error`


class AgentVectorSearchModeEnum(str, Enum):
    """Cách tìm vector."""
    local = "local"  # tải vector về RAM (cache theo revision của kho) rồi numpy — mọi MongoDB
    atlas = "atlas"  # $vectorSearch của MongoDB Atlas — cần tạo Vector Search index
