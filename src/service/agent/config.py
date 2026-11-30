"""Cấu hình tĩnh (model embedding, provider LLM, giới hạn upload) và số liệu tổng quan."""
from schemas.agent import (
    AgentConfigModel,
    AgentDocumentStatusEnum,
    AgentEmbeddingInfoModel,
    AgentOverviewCountsModel,
    AgentOverviewModel,
)
from service.agent import db as agent_db
from service.agent import document as agent_document
from service.agent import embedding as agent_embedding
from service.agent import kb as agent_kb
from service.agent import llm as agent_llm
from service.agent import profiles as agent_profiles
def config() -> AgentConfigModel:
    return AgentConfigModel(
        embeddings=[
            AgentEmbeddingInfoModel(
                name=model,
                repo=spec.repo,
                dim=spec.dim,
                note=spec.note,
                loaded=agent_embedding.is_loaded(model),
            )
            for model, spec in agent_embedding.EMBEDDING_SPECS.items()
        ],
        providers=agent_llm.provider_infos(),
        database=agent_db.status(),
        default_system_prompt=agent_profiles.DEFAULT_SYSTEM_PROMPT,
        max_files=agent_kb.MAX_FILES,
        max_file_mb=agent_kb.MAX_FILE_MB,
        supported_exts=sorted(agent_document.SUPPORTED_EXTS),
    )


def overview() -> AgentOverviewModel:
    database = agent_db.status()
    if not database.connected:
        return AgentOverviewModel(database=database, counts=None)
    db = agent_db.get_db()
    return AgentOverviewModel(
        database=database,
        counts=AgentOverviewCountsModel(
            knowledge_bases=db.knowledge_bases.count_documents({}),
            documents=db.documents.count_documents({}),
            documents_ready=db.documents.count_documents(
                {"status": AgentDocumentStatusEnum.ready.value}
            ),
            chunks=db.chunks.count_documents({}),
            agents=db.agents.count_documents({}),
            conversations=db.conversations.count_documents({}),
            messages=db.messages.count_documents({}),
        ),
    )
