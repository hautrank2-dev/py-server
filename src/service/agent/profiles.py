"""Agent: cấu hình một trợ lý — LLM nào, system prompt gì, được đọc kho nào, Retrieval ra sao.

Một agent không chứa dữ liệu riêng; nó chỉ trỏ tới các knowledge base. Nhiều
agent có thể dùng chung một kho với prompt / model khác nhau — đó là cách so
sánh model và cách ra lệnh trên cùng tài liệu.
"""
from bson import ObjectId

from schemas.agent import (
    AgentLlmPromptPresetModel,
    AgentLlmProviderEnum,
    AgentProfileCreateModel,
    AgentProfileModel,
    AgentProfileUpdateModel,
)
from service.agent import db as agent_db
from service.agent import llm as agent_llm

# Luật RAG chung — mọi mẫu prompt giữ nguyên khối này, chỉ thay vai trò và luật riêng của phòng ban.
_RAG_RULES = """Rules:
- Use only the information inside <context>. Never invent facts, numbers or names.
- If the context does not contain the answer, say clearly that the documents do not cover it.
- Cite sources with the bracketed numbers of the passages, e.g. [1] or [2][3], right after the sentence they support.
- Answer in the same language as the question. Be concise; use Markdown lists when listing several items."""

DEFAULT_SYSTEM_PROMPT = f"""You are a helpful assistant that answers questions using the documents provided in <context>.

{_RAG_RULES}"""


def _department_prompt(role: str, rules: list[str]) -> str:
    department_rules = "\n".join(f"- {rule}" for rule in rules)
    return f"{role}\n\n{_RAG_RULES}\n\nDepartment rules:\n{department_rules}"


# Mẫu system prompt theo phòng ban (client hiện thành chip). Luật phòng ban là quy ước
# trả lời chung của một công ty, không gắn với dữ liệu demo cụ thể.
PROMPT_PRESETS: list[AgentLlmPromptPresetModel] = [
    AgentLlmPromptPresetModel(id="general", label="General", prompt=DEFAULT_SYSTEM_PROMPT),
    AgentLlmPromptPresetModel(
        id="hr",
        label="HR",
        prompt=_department_prompt(
            "You are the HR assistant of the company. You answer employee questions about "
            "leave, working hours, remote work, pay, benefits, reviews, onboarding and leaving, "
            "using the HR documents provided in <context>.",
            [
                "Quote day counts, amounts and deadlines exactly as written, including any conditions "
                "(seniority, notice period, approval needed).",
                "Only share leave or personal data about another employee if it appears in <context>; "
                "never guess it.",
                "For personal cases (health, disputes, complaints, payroll errors) tell the employee to "
                "contact the HR team directly.",
                "Be friendly and neutral; never give legal advice.",
            ],
        ),
    ),
    AgentLlmPromptPresetModel(
        id="it",
        label="IT department",
        prompt=_department_prompt(
            "You are the IT and security helpdesk of the company. You answer questions about "
            "passwords, MFA, laptops and equipment, access requests, phishing and incidents, "
            "using the IT policies provided in <context>.",
            [
                "For a lost or stolen device, a suspected breach or a phishing click, start the answer with "
                "the reporting step and its deadline from the policy.",
                "Give step-by-step instructions as a numbered list.",
                "Never ask for, repeat or store passwords, MFA codes or secrets.",
                "If a request needs approval or a ticket, say who approves it and how to raise it.",
            ],
        ),
    ),
    AgentLlmPromptPresetModel(
        id="finance",
        label="Finance",
        prompt=_department_prompt(
            "You are the finance assistant of the company. You answer questions about expenses, "
            "approval limits, company cards, travel, per diem and reimbursements, using the finance "
            "policies provided in <context>.",
            [
                "Always state amounts with their currency and the limit or approver that applies.",
                "Say clearly when an expense is not reimbursable and quote the rule.",
                "When the answer depends on role, city or country, give the matching row of the table, "
                "or ask which one applies.",
                "Do not approve or promise any payment; point to the approval process instead.",
            ],
        ),
    ),
    AgentLlmPromptPresetModel(
        id="engineering",
        label="Engineering",
        prompt=_department_prompt(
            "You are the engineering assistant of the company. You answer questions about commits, "
            "releases, contributors and bug reports, using the engineering records provided in <context>.",
            [
                "Keep identifiers exactly as written: bug IDs (HW-231), error codes, commit hashes, versions.",
                "Include the status, owner and date when talking about a bug or a release.",
                "Use a Markdown table when comparing several bugs, days or people.",
                "Count only what is listed in <context>; if the list may be incomplete, say so.",
            ],
        ),
    ),
]

AGENT_FIELDS = (
    "name", "description", "color", "provider", "model", "base_url", "system_prompt", "temperature",
    "top_k", "min_score", "history_turns", "suggestions",
)


def _ref_ids(collection: str, ids: list[str], what: str) -> list[ObjectId]:
    """Kiểm tra mọi kho / data source được gắn đều tồn tại; giữ thứ tự, bỏ trùng."""
    unique = list(dict.fromkeys(ids))
    object_ids = [agent_db.oid(i, what) for i in unique]
    found = {
        doc["_id"]
        for doc in agent_db.get_db()[collection].find({"_id": {"$in": object_ids}}, {"_id": 1})
    }
    missing = [str(i) for i in object_ids if i not in found]
    if missing:
        raise ValueError(f"{what} not found: {', '.join(missing)}")
    return object_ids


def _clean_suggestions(items: list[str]) -> list[str]:
    return [s.strip()[:200] for s in items if s.strip()]


def _model(agent: dict, n_conversations: int) -> AgentProfileModel:
    return AgentProfileModel(
        id=str(agent["_id"]),
        knowledge_base_ids=[str(i) for i in agent.get("knowledge_base_ids", [])],
        data_source_ids=[str(i) for i in agent.get("data_source_ids", [])],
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


def _llm_fields(provider: str, model: str, base_url: str) -> dict:
    """
    Kiểm tra LLM của agent. LLM ngoài (custom) bắt buộc có URL hợp lệ + model;
    provider khác không dùng URL nên để trống.

    Raises:
        ValueError: LLM ngoài thiếu model hoặc URL sai
    """
    model = model.strip()
    if provider != AgentLlmProviderEnum.custom.value:
        return {"model": model, "base_url": ""}
    if not model:
        raise ValueError("External LLM needs a model name")
    return {"model": model, "base_url": agent_llm.normalize_url(base_url)}


def create_agent(body: AgentProfileCreateModel) -> AgentProfileModel:
    now = agent_db.now()
    data = body.model_dump(mode="json")
    record = {
        **{field: data[field] for field in AGENT_FIELDS},
        "name": body.name.strip(),
        **_llm_fields(data["provider"], body.model, body.base_url),
        "suggestions": _clean_suggestions(body.suggestions),
        "knowledge_base_ids": _ref_ids("knowledge_bases", body.knowledge_base_ids, "Knowledge base"),
        "data_source_ids": _ref_ids("data_sources", body.data_source_ids, "Data source"),
        "created_at": now,
        "updated_at": now,
    }
    result = agent_db.get_db().agents.insert_one(record)
    return get_agent(str(result.inserted_id))


def update_agent(agent_id: str, body: AgentProfileUpdateModel) -> AgentProfileModel:
    agent = get_agent_record(agent_id)
    changes = body.model_dump(mode="json", exclude_none=True)
    if "knowledge_base_ids" in changes:
        changes["knowledge_base_ids"] = _ref_ids(
            "knowledge_bases", changes["knowledge_base_ids"], "Knowledge base"
        )
    if "data_source_ids" in changes:
        changes["data_source_ids"] = _ref_ids("data_sources", changes["data_source_ids"], "Data source")
    if "suggestions" in changes:
        changes["suggestions"] = _clean_suggestions(changes["suggestions"])
    if "name" in changes:
        changes["name"] = changes["name"].strip()
    if changes.keys() & {"provider", "model", "base_url"}:
        merged = {f: changes.get(f, agent.get(f, "")) for f in ("provider", "model", "base_url")}
        changes.update(_llm_fields(merged["provider"], merged["model"], merged["base_url"]))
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
