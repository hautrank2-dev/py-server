"""Cấu hình tĩnh (model embedding, provider LLM, giới hạn upload) và số liệu tổng quan."""
from schemas.agent import (
    AgentConfigModel,
    DocumentStatusEnum,
    EmbeddingInfoModel,
    OverviewCountsModel,
    OverviewModel,
)
from service import agent_db, agent_document, agent_embedding, agent_kb, agent_llm, agent_profiles


def config() -> AgentConfigModel:
    return AgentConfigModel(
        embeddings=[
            EmbeddingInfoModel(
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


def overview() -> OverviewModel:
    database = agent_db.status()
    if not database.connected:
        return OverviewModel(database=database, counts=None)
    db = agent_db.get_db()
    return OverviewModel(
        database=database,
        counts=OverviewCountsModel(
            knowledge_bases=db.knowledge_bases.count_documents({}),
            documents=db.documents.count_documents({}),
            documents_ready=db.documents.count_documents(
                {"status": DocumentStatusEnum.ready.value}
            ),
            chunks=db.chunks.count_documents({}),
            agents=db.agents.count_documents({}),
            conversations=db.conversations.count_documents({}),
            messages=db.messages.count_documents({}),
        ),
    )
