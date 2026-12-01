"""Dto dùng nội bộ service agent (NamedTuple, không trả thẳng ra API)."""
from typing import NamedTuple

import numpy as np

from schemas.agent.enums import AgentLlmProviderEnum
from schemas.agent.retrieval import AgentRetrievalModel


class AgentEmbeddingSpecDto(NamedTuple):
    """Cấu hình một model embedding."""
    repo: str            # repo Hugging Face
    dim: int             # số chiều vector
    max_seq_length: int  # số token tối đa model đọc; phần dài hơn bị cắt
    query_prefix: str    # bge-en thêm instruction trước câu hỏi; MiniLM không cần
    passage_prefix: str
    note: str


class AgentLlmProviderSpecDto(NamedTuple):
    """Cấu hình mặc định một nhà cung cấp LLM."""
    base_url: str
    env_key: str | None  # tên biến môi trường chứa API key; None = không cần key
    default_model: str
    suggested_models: tuple[str, ...]
    note: str


class AgentLlmTargetDto(NamedTuple):
    """Nhà cung cấp + model cụ thể sẽ gọi cho một lượt trả lời."""
    provider: AgentLlmProviderEnum
    base_url: str
    api_key: str
    model: str


class AgentSectionDto(NamedTuple):
    """Một khối chữ tách từ file: PDF tách theo trang, file khác là một khối."""
    page: int | None
    text: str


class AgentChunkDto(NamedTuple):
    """Một chunk vừa chia, chưa có vector."""
    page: int | None
    text: str


class AgentKbIndexDto(NamedTuple):
    """Ma trận vector của một kho trong RAM (chế độ local)."""
    revision: int
    matrix: np.ndarray   # (n_chunks, dim), hàng i ↔ chunk_ids[i]
    chunk_ids: list      # ObjectId của chunk theo đúng thứ tự hàng


class AgentPreparedTurnDto(NamedTuple):
    """Mọi thứ đã sẵn sàng cho một lượt trả lời, trước khi gọi LLM."""
    target: AgentLlmTargetDto
    retrieval: "AgentRetrievalModel | None"  # None nếu agent không gắn kho nào
    messages: list[dict]                # prompt đầy đủ gửi cho LLM
    temperature: float
    data_sources: list[dict]            # record data source agent được truy vấn; rỗng = không có tool


class AgentLlmToolDto(NamedTuple):
    """Một tool khai báo cho LLM (trung lập: claude.py / openai_compat.py tự đổi sang định dạng riêng)."""
    name: str
    description: str
    input_schema: dict  # JSON Schema của input


class AgentToolOutcomeDto(NamedTuple):
    """Kết quả chạy một tool: chữ gửi lại cho LLM + bản ghi để hiện trên UI."""
    content: str
    is_error: bool
    call: dict  # AgentToolCallModel dạng JSON
