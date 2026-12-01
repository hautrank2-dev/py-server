"""Kiểu dữ liệu cho domain agent: RAG Studio lưu trong MongoDB.

Các thực thể (mỗi cái một collection):
- KnowledgeBase: kho tài liệu, cố định model embedding + cách chia chunk
- Document: một file đã upload vào kho; được xử lý nền (queued → processing → ready | error)
- Chunk: một đoạn của tài liệu kèm vector — đơn vị được truy xuất
- Agent: cấu hình một trợ lý: LLM, system prompt, các kho được phép đọc, tham số Retrieval
- Conversation / Message: lịch sử hỏi đáp với một agent (trang QA)
- DataSource: database ngoài (MongoDB / PostgreSQL / MySQL) agent được truy vấn chỉ đọc

Quy ước đặt tên: mọi type có prefix `Agent` và suffix theo loại — Enum / Dto / Model / Type.
Mỗi nhóm một file trong package này; `__init__` re-export để import gọn:
`from schemas.agent import AgentKnowledgeBaseModel`.
"""
from schemas.agent.enums import (
    AgentEmbeddingModelEnum,
    AgentLlmProviderEnum,
    AgentDocumentStatusEnum,
    AgentVectorSearchModeEnum,
    AgentDataSourceTypeEnum,
)
from schemas.agent.dto import (
    AgentEmbeddingSpecDto,
    AgentLlmProviderSpecDto,
    AgentLlmTargetDto,
    AgentSectionDto,
    AgentChunkDto,
    AgentKbIndexDto,
    AgentPreparedTurnDto,
    AgentLlmToolDto,
    AgentToolOutcomeDto,
)
from schemas.agent.config import (
    AgentEmbeddingInfoModel,
    AgentLlmModelsModel,
    AgentLlmPromptPresetModel,
    AgentLlmProviderInfoModel,
    AgentDatabaseStatusModel,
    AgentConfigModel,
    AgentOverviewCountsModel,
    AgentOverviewModel,
)
from schemas.agent.knowledge_base import (
    AgentKnowledgeBaseCreateModel,
    AgentKnowledgeBaseUpdateModel,
    AgentKnowledgeBaseModel,
    AgentKnowledgeBaseUpdateResultModel,
)
from schemas.agent.document import (
    AgentDocumentModel,
    AgentUploadSkipModel,
    AgentUploadResultModel,
    AgentChunkInfoModel,
    AgentDocumentChunksModel,
)
from schemas.agent.retrieval import (
    AgentSearchRequestModel,
    AgentChunkHitModel,
    AgentRetrievalModel,
)
from schemas.agent.profile import (
    AgentProfileBaseModel,
    AgentProfileCreateModel,
    AgentProfileUpdateModel,
    AgentProfileModel,
    AgentAskRequestModel,
    AgentAskResultModel,
)
from schemas.agent.conversation import (
    AgentChatMessageInModel,
    AgentConversationCreateModel,
    AgentConversationUpdateModel,
    AgentConversationModel,
    AgentMessageMetaModel,
    AgentMessageModel,
    AgentConversationDetailModel,
    AgentMessageCreateModel,
)
from schemas.agent.data_source import (
    AgentDataSourceTableModel,
    AgentDataSourceFieldModel,
    AgentDataSourceTableSchemaModel,
    AgentDataSourceBaseModel,
    AgentDataSourceCreateModel,
    AgentDataSourceUpdateModel,
    AgentDataSourceModel,
    AgentDataSourceProbeRequestModel,
    AgentDataSourceProbeModel,
    AgentToolCallModel,
)
from schemas.agent.lab import (
    AgentChunkPreviewModel,
    AgentEmbedRequestModel,
    AgentEmbedVectorModel,
    AgentEmbedResultModel,
)
