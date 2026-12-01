"""Enum của domain agent."""
from enum import Enum


class AgentEmbeddingModelEnum(str, Enum):
    """Model embedding văn bản, chạy local bằng sentence-transformers."""
    bge_base_en = "bge-base-en"  # BAAI/bge-base-en-v1.5: tiếng Anh, 768 chiều, ~440MB
    minilm = "minilm"            # all-MiniLM-L6-v2: tiếng Anh, 384 chiều, ~90MB


class AgentLlmProviderEnum(str, Enum):
    """Nhà cung cấp LLM. Claude (anthropic) dùng SDK riêng; các provider khác có API chuẩn OpenAI."""
    anthropic = "anthropic"  # Claude — ANTHROPIC_API_KEY
    groq = "groq"
    gemini = "gemini"
    openrouter = "openrouter"
    ollama = "ollama"
    custom = "custom"  # server bên ngoài tương thích OpenAI, URL lưu theo từng agent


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


class AgentDataSourceTypeEnum(str, Enum):
    """Loại database ngoài mà agent được đọc (data source)."""
    mongodb = "mongodb"
    postgres = "postgres"
    mysql = "mysql"  # cả MariaDB
