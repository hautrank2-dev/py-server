"""Agent (profile): cấu hình một trợ lý, và API hỏi nhanh `ask`."""
from datetime import datetime

from pydantic import BaseModel, Field

from schemas.agent.conversation import AgentChatMessageInModel
from schemas.agent.enums import AgentLlmProviderEnum
from schemas.agent.retrieval import AgentChunkHitModel


class AgentProfileBaseModel(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    description: str = Field("", max_length=500)
    color: str = Field("sky", max_length=20)  # tên màu Tailwind cho avatar
    provider: AgentLlmProviderEnum = AgentLlmProviderEnum.groq
    model: str = Field("", max_length=200, description="Rỗng = model mặc định của provider")
    system_prompt: str = Field(..., min_length=1, max_length=20000)
    temperature: float = Field(0.2, ge=0.0, le=1.5)
    knowledge_base_ids: list[str] = Field(default_factory=list, max_length=20)
    top_k: int = Field(5, ge=1, le=20)
    min_score: float = Field(0.0, ge=-1.0, le=1.0)
    history_turns: int = Field(3, ge=0, le=10, description="Số cặp hỏi–đáp cũ gửi kèm")
    suggestions: list[str] = Field(default_factory=list, max_length=6)


class AgentProfileCreateModel(AgentProfileBaseModel):
    pass


class AgentProfileUpdateModel(BaseModel):
    """Chỉ gửi field muốn đổi."""
    name: str | None = Field(None, min_length=1, max_length=80)
    description: str | None = Field(None, max_length=500)
    color: str | None = Field(None, max_length=20)
    provider: AgentLlmProviderEnum | None = None
    model: str | None = Field(None, max_length=200)
    system_prompt: str | None = Field(None, min_length=1, max_length=20000)
    temperature: float | None = Field(None, ge=0.0, le=1.5)
    knowledge_base_ids: list[str] | None = Field(None, max_length=20)
    top_k: int | None = Field(None, ge=1, le=20)
    min_score: float | None = Field(None, ge=-1.0, le=1.0)
    history_turns: int | None = Field(None, ge=0, le=10)
    suggestions: list[str] | None = Field(None, max_length=6)


class AgentProfileModel(AgentProfileBaseModel):
    id: str
    n_conversations: int
    created_at: datetime
    updated_at: datetime


class AgentAskRequestModel(BaseModel):
    """Hỏi một câu, không lưu hội thoại — dùng để tích hợp agent vào ứng dụng khác."""
    question: str = Field(..., min_length=1, max_length=4000)
    history: list[AgentChatMessageInModel] = Field(default_factory=list, max_length=20)


class AgentAskResultModel(BaseModel):
    answer: str
    provider: AgentLlmProviderEnum
    model: str
    sources: list[AgentChunkHitModel]
    retrieval_ms: float
    llm_ms: float
