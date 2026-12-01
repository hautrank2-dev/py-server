"""Hội thoại và tin nhắn với một agent (trang QA)."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from schemas.agent.data_source import AgentToolCallModel
from schemas.agent.enums import AgentLlmProviderEnum
from schemas.agent.retrieval import AgentRetrievalModel


class AgentChatMessageInModel(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., max_length=20000)


class AgentConversationCreateModel(BaseModel):
    agent_id: str
    title: str = Field("", max_length=200)


class AgentConversationUpdateModel(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)


class AgentConversationModel(BaseModel):
    id: str
    agent_id: str
    agent_name: str
    title: str
    n_messages: int
    created_at: datetime
    updated_at: datetime


class AgentMessageMetaModel(BaseModel):
    """Thông tin kỹ thuật của một câu trả lời — để học / debug."""
    provider: AgentLlmProviderEnum | None = None
    model: str | None = None
    retrieval: AgentRetrievalModel | None = None
    tool_calls: list[AgentToolCallModel] = Field(default_factory=list)  # truy vấn data source
    prompt: list[dict] = Field(default_factory=list)  # đúng các message đã gửi cho LLM
    llm_ms: float | None = None
    temperature: float | None = None


class AgentMessageModel(BaseModel):
    id: str
    conversation_id: str
    role: Literal["user", "assistant"]
    content: str
    status: Literal["done", "error", "stopped"]
    error: str | None = None
    meta: AgentMessageMetaModel | None = None
    created_at: datetime


class AgentConversationDetailModel(BaseModel):
    conversation: AgentConversationModel
    messages: list[AgentMessageModel]


class AgentMessageCreateModel(BaseModel):
    content: str = Field(..., min_length=1, max_length=4000)
    # Đổi LLM cho riêng câu hỏi này; bỏ trống = dùng LLM của agent.
    provider: AgentLlmProviderEnum | None = None
    model: str = Field("", max_length=200, description="Rỗng = model mặc định của provider")
