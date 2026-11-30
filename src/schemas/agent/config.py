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
    max_files: int
    max_file_mb: int
    supported_exts: list[str]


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
