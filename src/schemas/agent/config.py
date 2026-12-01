"""Cấu hình tĩnh cho client dựng form và số liệu tổng quan."""
from typing import Literal

from pydantic import BaseModel

from schemas.agent.enums import (
    AgentEmbeddingModelEnum,
    AgentLlmProviderEnum,
    AgentVectorSearchModeEnum,
)


class AgentEmbeddingInfoModel(BaseModel):
    name: AgentEmbeddingModelEnum
    repo: str
    dim: int
    note: str
    loaded: bool  # đã nằm trong RAM chưa (chưa thì lần dùng đầu sẽ load / tải)


class AgentLlmProviderInfoModel(BaseModel):
    name: AgentLlmProviderEnum
    base_url: str
    default_model: str
    suggested_models: list[str]
    env_key: str | None
    configured: bool  # đã có API key trong môi trường chưa
    note: str


class AgentLlmPromptPresetModel(BaseModel):
    """Mẫu system prompt theo phòng ban — client hiện thành chip."""
    id: str
    label: str
    prompt: str


class AgentLlmModelsModel(BaseModel):
    """Model đang có trên một server LLM (gọi GET <base_url>/models)."""
    provider: AgentLlmProviderEnum
    base_url: str
    models: list[str]
    error: str | None = None  # không kết nối được / URL sai — client vẫn cho nhập tay


class AgentDatabaseStatusModel(BaseModel):
    configured: bool               # có MONGODB_URI chưa
    connected: bool
    database: str
    mode: Literal["mongodb", "mongomock", "none"]
    vector_search: AgentVectorSearchModeEnum
    error: str | None = None


class AgentConfigModel(BaseModel):
    """Thông tin tĩnh để client dựng form."""
    embeddings: list[AgentEmbeddingInfoModel]
    providers: list[AgentLlmProviderInfoModel]
    database: AgentDatabaseStatusModel
    default_system_prompt: str
    prompt_presets: list[AgentLlmPromptPresetModel]
    max_files: int
    max_file_mb: int
    supported_exts: list[str]
    # Data source tắt mặc định: server deploy công khai không nên giữ URI database của ai.
    data_sources_enabled: bool


class AgentOverviewCountsModel(BaseModel):
    knowledge_bases: int
    documents: int
    documents_ready: int
    chunks: int
    agents: int
    conversations: int
    messages: int


class AgentOverviewModel(BaseModel):
    database: AgentDatabaseStatusModel
    counts: AgentOverviewCountsModel | None  # None khi chưa kết nối được DB
