"""Agent: cấu hình một trợ lý — LLM nào, system prompt gì, được đọc kho nào, Retrieval ra sao.

Một agent không chứa dữ liệu riêng; nó chỉ trỏ tới các knowledge base. Nhiều
agent có thể dùng chung một kho với prompt / model khác nhau — đó là cách so
sánh model và cách ra lệnh trên cùng tài liệu.
"""
from bson import ObjectId

from schemas.agent import (
    AgentProfileCreateModel,
    AgentProfileModel,
    AgentProfileUpdateModel,
)
from service.agent import db as agent_db
DEFAULT_SYSTEM_PROMPT = """You are a helpful assistant that answers questions using the documents provided in <context>.

Rules:
- Use only the information inside <context>. Never invent facts, numbers or names.
- If the context does not contain the answer, say clearly that the documents do not cover it.
- Cite sources with the bracketed numbers of the passages, e.g. [1] or [2][3], right after the sentence they support.
- Answer in the same language as the question. Be concise; use Markdown lists when listing several items."""

AGENT_FIELDS = (
    "name", "description", "color", "provider", "model", "system_prompt", "temperature",
    "top_k", "min_score", "history_turns", "suggestions",
)


def _kb_object_ids(ids: list[str]) -> list[ObjectId]:
    """Kiểm tra mọi kho tồn tại; giữ thứ tự, bỏ trùng."""
    unique = list(dict.fromkeys(ids))
    object_ids = [agent_db.oid(i, "Knowledge base") for i in unique]
    found = {
        kb["_id"]
        for kb in agent_db.get_db().knowledge_bases.find({"_id": {"$in": object_ids}}, {"_id": 1})
    }
    missing = [str(i) for i in object_ids if i not in found]
    if missing:
        raise ValueError(f"Knowledge base not found: {', '.join(missing)}")
    return object_ids


def _clean_suggestions(items: list[str]) -> list[str]:
    return [s.strip()[:200] for s in items if s.strip()]


def _model(agent: dict, n_conversations: int) -> AgentProfileModel:
    return AgentProfileModel(
        id=str(agent["_id"]),
        knowledge_base_ids=[str(i) for i in agent.get("knowledge_base_ids", [])],
        n_conversations=n_conversations,
        created_at=agent["created_at"],
        updated_at=agent["updated_at"],
        **{field: agent[field] for field in AGENT_FIELDS if field in agent},
    )


def get_agent_record(agent_id: str) -> dict:
    db = agent_db.get_db()
    return agent_db.find_or_404(db.agents, agent_db.oid(agent_id, "Agent"), "Agent")


def list_agents() -> list[AgentProfileModel]:
    db = agent_db.get_db()
    agents = list(db.agents.find().sort("updated_at", -1))
    counts: dict = {}
    for conv in db.conversations.find({}, {"agent_id": 1}):
        counts[conv["agent_id"]] = counts.get(conv["agent_id"], 0) + 1
    return [_model(agent, counts.get(agent["_id"], 0)) for agent in agents]


def get_agent(agent_id: str) -> AgentProfileModel:
    agent = get_agent_record(agent_id)
    n = agent_db.get_db().conversations.count_documents({"agent_id": agent["_id"]})
    return _model(agent, n)


def create_agent(body: AgentProfileCreateModel) -> AgentProfileModel:
    now = agent_db.now()
    data = body.model_dump(mode="json")
    record = {
        **{field: data[field] for field in AGENT_FIELDS},
        "name": body.name.strip(),
        "model": body.model.strip(),
        "suggestions": _clean_suggestions(body.suggestions),
        "knowledge_base_ids": _kb_object_ids(body.knowledge_base_ids),
        "created_at": now,
        "updated_at": now,
    }
    result = agent_db.get_db().agents.insert_one(record)
    return get_agent(str(result.inserted_id))


def update_agent(agent_id: str, body: AgentProfileUpdateModel) -> AgentProfileModel:
    agent = get_agent_record(agent_id)
    changes = body.model_dump(mode="json", exclude_none=True)
    if "knowledge_base_ids" in changes:
        changes["knowledge_base_ids"] = _kb_object_ids(changes["knowledge_base_ids"])
    if "suggestions" in changes:
        changes["suggestions"] = _clean_suggestions(changes["suggestions"])
    for field in ("name", "model"):
        if field in changes:
            changes[field] = changes[field].strip()
    agent_db.get_db().agents.update_one(
        {"_id": agent["_id"]}, {"$set": {**changes, "updated_at": agent_db.now()}}
    )
    return get_agent(agent_id)


def delete_agent(agent_id: str) -> None:
    """Xoá agent cùng mọi hội thoại và tin nhắn của nó."""
    db = agent_db.get_db()
    agent = get_agent_record(agent_id)
    conv_ids = [c["_id"] for c in db.conversations.find({"agent_id": agent["_id"]}, {"_id": 1})]
    db.messages.delete_many({"conversation_id": {"$in": conv_ids}})
    db.conversations.delete_many({"agent_id": agent["_id"]})
    db.agents.delete_one({"_id": agent["_id"]})
