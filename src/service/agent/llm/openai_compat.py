"""LLM có API chuẩn OpenAI (Chat Completions): Groq, Gemini, OpenRouter, Ollama, server ngoài.

Chỉ cần một client `openai`: đổi base_url + api_key + model là đổi được nhà cung cấp.
Tool calling theo chuẩn OpenAI: `tool_calls` đến dần trong stream (tên trước, `arguments`
từng mẩu JSON), gom lại rồi chạy, gửi kết quả bằng message role "tool".
"""
import json
from collections.abc import Callable, Iterator
from urllib.parse import urlparse

from schemas.agent import AgentLlmTargetDto, AgentLlmToolDto, AgentToolOutcomeDto


def normalize_url(url: str) -> str:
    """
    Chuẩn hoá URL server: chỉ có host (vd http://localhost:11434) thì thêm `/v1`,
    nơi đặt API tương thích OpenAI; có path rồi thì giữ nguyên.

    Raises:
        ValueError: không phải URL http(s)
    """
    url = url.strip().rstrip("/")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Invalid LLM URL {url!r} — use http(s)://host[:port][/path]")
    return url if parsed.path else f"{url}/v1"


def stream_chat(
    target: AgentLlmTargetDto,
    messages: list[dict],
    temperature: float,
    tools: list[AgentLlmToolDto],
    execute: Callable[[str, dict], AgentToolOutcomeDto] | None,
    max_rounds: int,
) -> Iterator[tuple[str, dict]]:
    """
    Gọi Chat Completions dạng stream. Yield ("delta", {text}); khi có tool:
    ("tool_start", {tool, input}) rồi ("tool_result", call) cho mỗi lời gọi.
    """
    from openai import OpenAI

    client = OpenAI(base_url=target.base_url, api_key=target.api_key, timeout=120, max_retries=1)
    extra = {}
    if tools:
        extra["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.input_schema,
                },
            }
            for t in tools
        ]
    turns = list(messages)
    separate = False  # chữ của lượt trước tool ("Let me check…") cách câu trả lời một dòng
    for _ in range(max_rounds + 1):
        stream = client.chat.completions.create(
            model=target.model,
            messages=turns,
            temperature=temperature,
            stream=True,
            **extra,
        )
        text, calls = "", {}
        for event in stream:
            if not event.choices:
                continue
            delta = event.choices[0].delta
            if delta.content:
                chunk = delta.content
                if separate:
                    chunk, separate = "\n\n" + chunk.lstrip(), False
                elif not text and turns[-1]["role"] == "tool":
                    chunk = chunk.lstrip()  # model hay mở đầu câu trả lời sau tool bằng dòng trống
                text += delta.content
                yield "delta", {"text": chunk}
            for tool_call in delta.tool_calls or []:
                index = tool_call.index if tool_call.index is not None else len(calls)
                slot = calls.setdefault(index, {"id": "", "name": "", "arguments": ""})
                slot["id"] = tool_call.id or slot["id"]
                if tool_call.function:
                    slot["name"] = tool_call.function.name or slot["name"]
                    slot["arguments"] += tool_call.function.arguments or ""
        if not calls or execute is None:
            return

        for index, slot in calls.items():
            slot["id"] = slot["id"] or f"call_{index}"  # vài server (Gemini) không gửi id
        turns.append({
            "role": "assistant",
            "content": text or None,
            "tool_calls": [
                {
                    "id": slot["id"],
                    "type": "function",
                    "function": {"name": slot["name"], "arguments": slot["arguments"] or "{}"},
                }
                for slot in calls.values()
            ],
        })
        for slot in calls.values():
            try:
                tool_input = json.loads(slot["arguments"] or "{}")
            except json.JSONDecodeError:
                tool_input = None
            if isinstance(tool_input, dict):
                yield "tool_start", {"tool": slot["name"], "input": tool_input}
                outcome = execute(slot["name"], tool_input)
                yield "tool_result", outcome.call
                content = outcome.content
            else:
                content = json.dumps({"error": "Tool arguments must be a JSON object"})
            turns.append({"role": "tool", "tool_call_id": slot["id"], "content": content})
        separate = bool(text.strip())
    yield "delta", {"text": "\n\n_(Stopped: too many database queries for one answer.)_"}


def list_models(base_url: str, api_key: str) -> list[str]:
    """
    Tên các model trên server (GET <base_url>/models), đã sắp xếp.

    Raises:
        Exception: server tắt, sai URL, không phải API OpenAI… (lỗi của SDK `openai`)
    """
    from openai import OpenAI

    client = OpenAI(base_url=base_url, api_key=api_key or "none", timeout=3, max_retries=0)
    return sorted(m.id for m in client.models.list())


def describe_error(err: Exception, target: AgentLlmTargetDto, connect_hint: str = "") -> str:
    """Thông báo lỗi đọc được cho các lỗi thường gặp của SDK `openai`."""
    import openai

    name = f"{target.provider.value} ({target.model})"
    if isinstance(err, openai.APIConnectionError):
        return f"Cannot connect to {target.base_url}{connect_hint}"
    if isinstance(err, openai.AuthenticationError):
        return f"API key rejected by {name}"
    if isinstance(err, openai.RateLimitError):
        return f"Rate limit reached on {name} — wait a bit, lower top_k, or switch provider"
    if isinstance(err, openai.NotFoundError):
        return f"Model not found on {name} — check the model name"
    if isinstance(err, openai.APIStatusError):
        return f"{name} returned {err.status_code}: {err.message}"
    return f"{name} failed: {err}"
