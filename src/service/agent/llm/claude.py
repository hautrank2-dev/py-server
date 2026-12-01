"""LLM Claude của Anthropic qua SDK chính thức `anthropic` (Messages API, không qua lớp OpenAI).

Key đọc từ ANTHROPIC_API_KEY. Khác các provider kiểu OpenAI ở vài điểm:
- System prompt là tham số `system` riêng, không phải một message role "system".
- Không gửi `temperature`: các model Claude hiện tại từ chối tham số sampling (400).
  Độ "kỹ" của câu trả lời chỉnh bằng `output_config.effort`.
- Thinking luôn bật (adaptive) trên các model hiện tại; mặc định không trả nội dung thinking,
  nên stream chỉ có chữ của câu trả lời.
- Model có thể từ chối (stop_reason "refusal"). Opus / Sonnet bật server-side fallback:
  bị từ chối thì API tự chạy lại trên model dự phòng trong cùng request.
- Tool calling: stop_reason "tool_use" → chạy tool, gửi lại `tool_result` rồi gọi tiếp. Nội dung
  assistant (gồm cả block thinking) phải gửi lại nguyên vẹn ở lượt sau.
"""
from collections.abc import Callable, Iterator

from schemas.agent import AgentLlmTargetDto, AgentLlmToolDto, AgentToolOutcomeDto

BASE_URL = "https://api.anthropic.com"
DEFAULT_MODEL = "claude-opus-5-5"
MODELS = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5")
MAX_TOKENS = 16000
# RAG chỉ cần đọc vài đoạn context rồi trả lời — medium đủ chính xác mà nhanh hơn high.
EFFORT = "medium"
# Model hỗ trợ fallback "default" (Haiku không có server-side fallback).
_FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5", "claude-fable-5-2"}
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


def stream_chat(
    target: AgentLlmTargetDto,
    messages: list[dict],
    tools: list[AgentLlmToolDto],
    execute: Callable[[str, dict], AgentToolOutcomeDto] | None,
    max_rounds: int,
) -> Iterator[tuple[str, dict]]:
    """
    Gọi Messages API dạng stream. Yield ("delta", {text}); khi có tool:
    ("tool_start", {tool, input}) rồi ("tool_result", call) cho mỗi lời gọi.
    """
    import anthropic

    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    turns = [m for m in messages if m["role"] != "system"]
    extra = (
        {"betas": [_FALLBACK_BETA], "fallbacks": "default"}
        if target.model in _FALLBACK_MODELS
        else {}
    )

    if tools:
        extra["tools"] = [
            {"name": t.name, "description": t.description, "input_schema": t.input_schema}
            for t in tools
        ]

    client = anthropic.Anthropic(api_key=target.api_key, timeout=120, max_retries=1)
    separate = False  # chữ của lượt trước tool ("Let me check…") cách câu trả lời một dòng
    for _ in range(max_rounds + 1):
        with client.beta.messages.stream(
            model=target.model,
            max_tokens=MAX_TOKENS,
            system=system,
            messages=turns,
            output_config={"effort": EFFORT},
            **extra,
        ) as stream:
            for text in stream.text_stream:
                if separate:
                    text, separate = "\n\n" + text, False
                yield "delta", {"text": text}
            final = stream.get_final_message()
        if final.stop_reason != "tool_use" or execute is None:
            break
        turns.append({"role": "assistant", "content": final.content})
        results = []
        for block in final.content:
            if block.type == "tool_use":
                yield "tool_start", {"tool": block.name, "input": block.input}
                outcome = execute(block.name, block.input)
                yield "tool_result", outcome.call
                results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": outcome.content,
                    "is_error": outcome.is_error,
                })
        turns.append({"role": "user", "content": results})
        separate = any(b.type == "text" and b.text.strip() for b in final.content)
    else:
        yield "delta", {"text": "\n\n_(Stopped: too many database queries for one answer.)_"}
        return

    if final.stop_reason == "refusal":
        category = final.stop_details.category if final.stop_details else None
        note = f" — {category}" if category else ""
        yield "delta", {"text": f"\n\n_(Claude declined to answer{note}.)_"}
    elif final.stop_reason == "max_tokens":
        yield "delta", {"text": "\n\n_(Answer cut off: reached the output token limit.)_"}


def describe_error(err: Exception, target: AgentLlmTargetDto) -> str:
    """Thông báo lỗi đọc được cho các lỗi thường gặp của SDK `anthropic`."""
    import anthropic

    name = f"anthropic ({target.model})"
    if isinstance(err, anthropic.AuthenticationError):
        return f"ANTHROPIC_API_KEY rejected by {name}"
    if isinstance(err, anthropic.PermissionDeniedError):
        return f"This API key has no access to {name}"
    if isinstance(err, anthropic.NotFoundError):
        return f"Model not found on {name} — check the model name"
    if isinstance(err, anthropic.RateLimitError):
        return f"Rate limit reached on {name} — wait a bit or lower top_k"
    if isinstance(err, anthropic.APIStatusError):
        return f"{name} returned {err.status_code}: {err.message}"
    if isinstance(err, anthropic.APIConnectionError):
        return f"Cannot connect to {BASE_URL}"
    return f"{name} failed: {err}"
