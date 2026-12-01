"""Hỏi đáp với agent: chuẩn bị prompt (Retrieval + lịch sử), gọi LLM, lưu hội thoại.

Một lượt trả lời:
1. `prepare_turn`: chọn LLM, Retrieval trên các kho của agent, ghép prompt. Agent có data
   source thì thêm mô tả các database vào system prompt và bật tool truy vấn.
   Lỗi cấu hình (thiếu API key…) ném ValueError trước khi ghi gì vào DB.
2. `stream_turn`: gọi LLM dạng stream, phát event context → (delta | tool_start | tool_result)…
   → done | error.
3. `send_message` bọc 2 bước trên: lưu câu hỏi, stream Server-Sent Events về client,
   rồi lưu câu trả lời kèm nguồn + prompt + thời gian (kể cả khi lỗi / bị dừng).
`ask` dùng cùng lõi nhưng không lưu gì — để tích hợp agent vào ứng dụng khác.
"""
import json
import time
from collections.abc import Iterator

from bson import ObjectId

from schemas.agent import (
    AgentAskRequestModel,
    AgentAskResultModel,
    AgentConversationCreateModel,
    AgentConversationDetailModel,
    AgentConversationModel,
    AgentLlmProviderEnum,
    AgentMessageMetaModel,
    AgentMessageModel,
    AgentPreparedTurnDto,
    AgentRetrievalModel,
)
from service.agent.rag import clock as agent_clock
from service.agent import data_sources as agent_data_sources
from service.agent import db as agent_db
from service.agent import llm as agent_llm
from service.agent import profiles as agent_profiles
from service.agent.rag import retrieval as agent_retrieval
from service.agent.rag import tools as agent_tools

HISTORY_CHARS = 4000
TITLE_CHARS = 60


class LlmCallError(RuntimeError):
    """LLM trả lỗi trong lúc trả lời (sai key, rate limit, model không có…) — API trả 502."""


# ======================= Prompt =======================

def _context_block(retrieval: AgentRetrievalModel) -> str:
    passages = []
    for hit in retrieval.hits:
        source = hit.filename + (f", p. {hit.page}" if hit.page else "")
        passages.append(f"[{hit.rank}] ({source})\n{hit.text}")
    # min_score có thể lọc hết chunk — nói thẳng với model thay vì để context trống.
    body = "\n\n".join(passages) or "(no passage passed the relevance threshold)"
    return f"<context>\n{body}\n</context>"


def prepare_turn(
    agent: dict,
    question: str,
    history: list[dict],
    provider: AgentLlmProviderEnum | None = None,
    model: str = "",
) -> AgentPreparedTurnDto:
    """
    Chọn LLM, chạy Retrieval trên các kho của agent và ghép prompt hoàn chỉnh.
    `provider` / `model` đổi LLM cho riêng lượt này (so sánh model trên cùng agent);
    knowledge base, prompt và tham số Retrieval vẫn là của agent.

    Raises:
        ValueError: provider chưa có API key, LLM ngoài thiếu URL / model
    """
    if provider is None:
        provider, model = AgentLlmProviderEnum(agent["provider"]), agent.get("model", "")
    # LLM ngoài chỉ dùng được URL đã lưu trên agent — client không gửi URL tuỳ ý theo từng câu.
    target = agent_llm.resolve(provider, model, agent.get("base_url", ""))

    db = agent_db.get_db()
    retrieval = None
    kb_ids = agent.get("knowledge_base_ids", [])
    if kb_ids:
        kbs = list(db.knowledge_bases.find({"_id": {"$in": kb_ids}}))
        if kbs:
            retrieval = agent_retrieval.search(
                db, kbs, question, agent["top_k"], agent["min_score"]
            )

    turns = agent.get("history_turns", 3)
    recent = history[-turns * 2:] if turns > 0 else []
    # LLM không biết hôm nay là ngày nào — cần để hiểu "yesterday", "last week"…
    parts = [agent_clock.date_line()]
    if retrieval:
        parts += [_context_block(retrieval), f"Question: {question}"]
    else:
        parts.append(question)
    user_content = "\n\n".join(parts)
    # Data source chỉ dùng khi server bật tính năng (tắt thì agent trả lời như chỉ có tài liệu).
    source_ids = agent.get("data_source_ids", [])
    data_sources = (
        list(db.data_sources.find({"_id": {"$in": source_ids}}))
        if source_ids and agent_data_sources.enabled()
        else []
    )
    system = agent["system_prompt"]
    if data_sources:
        system += "\n\n" + agent_tools.system_section(data_sources)
    messages = [
        {"role": "system", "content": system},
        *({"role": m["role"], "content": m["content"][:HISTORY_CHARS]} for m in recent),
        {"role": "user", "content": user_content},
    ]
    return AgentPreparedTurnDto(
        target=target,
        retrieval=retrieval,
        messages=messages,
        temperature=agent.get("temperature", 0.2),
        data_sources=data_sources,
    )


def stream_turn(prepared: AgentPreparedTurnDto) -> Iterator[tuple[str, dict]]:
    """Phát (event, data): context → (delta | tool_start | tool_result)… → done | error."""
    yield "context", {
        "provider": prepared.target.provider.value,
        "model": prepared.target.model,
        "retrieval": prepared.retrieval.model_dump(mode="json") if prepared.retrieval else None,
        "prompt": prepared.messages,
    }
    started = time.perf_counter()
    try:
        sources = prepared.data_sources
        yield from agent_llm.stream_chat(
            prepared.target,
            prepared.messages,
            prepared.temperature,
            agent_tools.build_tools(sources) if sources else None,
            (lambda name, tool_input: agent_tools.execute(sources, name, tool_input))
            if sources
            else None,
        )
    except Exception as e:
        yield "error", {"detail": agent_llm.describe_error(e, prepared.target)}
        return
    yield "done", {"llm_ms": round((time.perf_counter() - started) * 1000, 1)}


def _meta(
    prepared: AgentPreparedTurnDto, llm_ms: float | None, tool_calls: list[dict]
) -> AgentMessageMetaModel:
    return AgentMessageMetaModel(
        provider=prepared.target.provider,
        model=prepared.target.model,
        retrieval=prepared.retrieval,
        tool_calls=tool_calls,
        prompt=prepared.messages,
        llm_ms=llm_ms,
        temperature=prepared.temperature,
    )


# ======================= Hội thoại =======================

def _conversation_model(conv: dict, agent_name: str) -> AgentConversationModel:
    return AgentConversationModel(
        id=str(conv["_id"]),
        agent_id=str(conv["agent_id"]),
        agent_name=agent_name,
        title=conv.get("title") or "New conversation",
        n_messages=conv.get("n_messages", 0),
        created_at=conv["created_at"],
        updated_at=conv["updated_at"],
    )


def _message_model(msg: dict) -> AgentMessageModel:
    return AgentMessageModel(
        id=str(msg["_id"]),
        conversation_id=str(msg["conversation_id"]),
        role=msg["role"],
        content=msg["content"],
        status=msg.get("status", "done"),
        error=msg.get("error"),
        meta=msg.get("meta"),
        created_at=msg["created_at"],
    )


def _get_conversation(conversation_id: str) -> dict:
    db = agent_db.get_db()
    return agent_db.find_or_404(
        db.conversations, agent_db.oid(conversation_id, "Conversation"), "Conversation"
    )


def list_conversations(agent_id: str | None, limit: int) -> list[AgentConversationModel]:
    db = agent_db.get_db()
    query = {"agent_id": agent_db.oid(agent_id, "Agent")} if agent_id else {}
    convs = list(db.conversations.find(query).sort("updated_at", -1).limit(limit))
    names = {
        a["_id"]: a["name"]
        for a in db.agents.find({"_id": {"$in": list({c["agent_id"] for c in convs})}}, {"name": 1})
    }
    return [_conversation_model(c, names.get(c["agent_id"], "(deleted)")) for c in convs]


def create_conversation(body: AgentConversationCreateModel) -> AgentConversationModel:
    agent = agent_profiles.get_agent_record(body.agent_id)
    now = agent_db.now()
    record = {
        "agent_id": agent["_id"],
        "title": body.title.strip(),
        "n_messages": 0,
        "created_at": now,
        "updated_at": now,
    }
    result = agent_db.get_db().conversations.insert_one(record)
    record["_id"] = result.inserted_id
    return _conversation_model(record, agent["name"])


def get_conversation(conversation_id: str) -> AgentConversationDetailModel:
    db = agent_db.get_db()
    conv = _get_conversation(conversation_id)
    agent = db.agents.find_one({"_id": conv["agent_id"]}, {"name": 1})
    messages = db.messages.find({"conversation_id": conv["_id"]}).sort("created_at", 1)
    return AgentConversationDetailModel(
        conversation=_conversation_model(conv, agent["name"] if agent else "(deleted)"),
        messages=[_message_model(m) for m in messages],
    )


def rename_conversation(conversation_id: str, title: str) -> AgentConversationModel:
    db = agent_db.get_db()
    conv = _get_conversation(conversation_id)
    db.conversations.update_one({"_id": conv["_id"]}, {"$set": {"title": title.strip()}})
    return get_conversation(conversation_id).conversation


def delete_conversation(conversation_id: str) -> None:
    db = agent_db.get_db()
    conv = _get_conversation(conversation_id)
    db.messages.delete_many({"conversation_id": conv["_id"]})
    db.conversations.delete_one({"_id": conv["_id"]})


# ======================= Gửi tin nhắn (SSE) =======================

def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


def _completed_pairs(messages: list[dict]) -> list[dict]:
    """Chỉ giữ cặp hỏi → đáp đã xong; câu hỏi bị lỗi / bị dừng không làm nhiễu lượt sau."""
    pairs: list[dict] = []
    for question, answer in zip(messages, messages[1:]):
        if (
            question["role"] == "user"
            and answer["role"] == "assistant"
            and answer.get("status") == "done"
            and answer["content"]
        ):
            pairs.append({"role": "user", "content": question["content"]})
            pairs.append({"role": "assistant", "content": answer["content"]})
    return pairs


def _insert_message(conv_id: ObjectId, role: str, content: str, **extra) -> AgentMessageModel:
    db = agent_db.get_db()
    now = agent_db.now()
    record = {"conversation_id": conv_id, "role": role, "content": content, "created_at": now, **extra}
    record["_id"] = db.messages.insert_one(record).inserted_id
    db.conversations.update_one(
        {"_id": conv_id}, {"$set": {"updated_at": now}, "$inc": {"n_messages": 1}}
    )
    return _message_model(record)


def send_message(
    conversation_id: str,
    content: str,
    provider: AgentLlmProviderEnum | None = None,
    model: str = "",
) -> Iterator[str]:
    """
    Lưu câu hỏi, chạy RAG, stream câu trả lời và lưu lại.

    Raises:
        NotFoundError: hội thoại / agent không tồn tại
        ValueError: agent chưa cấu hình được LLM (thiếu API key)

    Returns:
        Iterator[str]: SSE `message` (câu hỏi đã lưu) → `context` → `delta`…
        → `done` (câu trả lời đã lưu) — hoặc `error` rồi `done` với status error
    """
    db = agent_db.get_db()
    conv = _get_conversation(conversation_id)
    agent = db.agents.find_one({"_id": conv["agent_id"]})
    if agent is None:
        raise ValueError("The agent of this conversation was deleted")

    question = content.strip()
    previous = list(
        db.messages.find(
            {"conversation_id": conv["_id"]}, {"role": 1, "content": 1, "status": 1}
        ).sort("created_at", 1)
    )
    prepared = prepare_turn(agent, question, _completed_pairs(previous), provider, model)

    user_message = _insert_message(conv["_id"], "user", question, status="done")
    if not conv.get("title"):
        db.conversations.update_one(
            {"_id": conv["_id"]}, {"$set": {"title": question[:TITLE_CHARS]}}
        )

    def events() -> Iterator[str]:
        yield _sse("message", user_message.model_dump(mode="json"))
        answer, status, error, llm_ms, tool_calls = "", "done", None, None, []
        try:
            for event, data in stream_turn(prepared):
                if event == "delta":
                    answer += data["text"]
                elif event == "tool_result":
                    tool_calls.append(data)
                elif event == "error":
                    status, error = "error", data["detail"]
                elif event == "done":
                    llm_ms = data["llm_ms"]
                    continue  # `done` gửi sau khi đã lưu, kèm id câu trả lời
                yield _sse(event, data)
        except GeneratorExit:
            # Client ngắt kết nối giữa chừng: vẫn lưu phần đã viết được.
            _insert_message(
                conv["_id"], "assistant", answer, status="stopped", error=None,
                meta=_meta(prepared, llm_ms, tool_calls).model_dump(mode="json"),
            )
            raise
        saved = _insert_message(
            conv["_id"], "assistant", answer, status=status, error=error,
            meta=_meta(prepared, llm_ms, tool_calls).model_dump(mode="json"),
        )
        yield _sse("done", {"message": saved.model_dump(mode="json")})

    return events()


# ======================= Ask (tích hợp) =======================

def ask(agent_id: str, body: AgentAskRequestModel) -> AgentAskResultModel:
    """
    Hỏi một câu, chờ câu trả lời đầy đủ, không lưu gì.

    Raises:
        ValueError: thiếu API key
        LlmCallError: LLM báo lỗi
    """
    agent = agent_profiles.get_agent_record(agent_id)
    history = [m.model_dump() for m in body.history]
    prepared = prepare_turn(agent, body.question.strip(), history, body.provider, body.model)
    answer, llm_ms, tool_calls = "", 0.0, []
    for event, data in stream_turn(prepared):
        if event == "delta":
            answer += data["text"]
        elif event == "tool_result":
            tool_calls.append(data)
        elif event == "error":
            raise LlmCallError(data["detail"])
        elif event == "done":
            llm_ms = data["llm_ms"]
    return AgentAskResultModel(
        answer=answer,
        provider=prepared.target.provider,
        model=prepared.target.model,
        sources=prepared.retrieval.hits if prepared.retrieval else [],
        tool_calls=tool_calls,
        retrieval_ms=prepared.retrieval.elapsed_ms if prepared.retrieval else 0.0,
        llm_ms=llm_ms,
    )
