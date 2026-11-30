"""Gọi LLM cho bước Generation của RAG qua API chuẩn OpenAI (Chat Completions).

Groq, Gemini, OpenRouter và Ollama đều có endpoint tương thích OpenAI, nên chỉ cần
một client `openai`: đổi base_url + api_key + model là đổi được nhà cung cấp.
API key đọc từ biến môi trường (file py-server/.env), không bao giờ nhận từ client.

Có thể ghi đè từng nhà cung cấp bằng biến môi trường:
<PROVIDER>_MODEL (vd GROQ_MODEL) và <PROVIDER>_BASE_URL (vd OLLAMA_BASE_URL).
"""
import os
from collections.abc import Iterator

from schemas.agent import (
    AgentLlmProviderEnum,
    AgentLlmProviderInfoModel,
    AgentLlmProviderSpecDto,
    AgentLlmTargetDto,
)

# Model mặc định là lựa chọn free tại thời điểm viết — danh sách free đổi thường xuyên,
# kiểm tra lại trên trang của từng nhà cung cấp nếu bị lỗi "model not found".
PROVIDER_SPECS: dict[AgentLlmProviderEnum, AgentLlmProviderSpecDto] = {
    AgentLlmProviderEnum.groq: AgentLlmProviderSpecDto(
        base_url="https://api.groq.com/openai/v1",
        env_key="GROQ_API_KEY",
        default_model="openai/gpt-oss-120b",
        suggested_models=(
            "openai/gpt-oss-120b",
            "openai/gpt-oss-20b",
            "llama-3.3-70b-versatile",
            "qwen/qwen3-32b",
        ),
        note="Free tier, very fast. Low tokens-per-minute limit, so keep top_k small.",
    ),
    AgentLlmProviderEnum.gemini: AgentLlmProviderSpecDto(
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        env_key="GEMINI_API_KEY",
        default_model="gemini-flash-latest",
        suggested_models=("gemini-flash-latest", "gemini-flash-lite-latest"),
        note="Generous free tier; Google may use free-tier data to improve its products.",
    ),
    AgentLlmProviderEnum.openrouter: AgentLlmProviderSpecDto(
        base_url="https://openrouter.ai/api/v1",
        env_key="OPENROUTER_API_KEY",
        default_model="openrouter/free",
        suggested_models=("openrouter/free", "meta-llama/llama-3.3-70b-instruct:free"),
        note="One key for many :free models; about 50 requests per day.",
    ),
    AgentLlmProviderEnum.ollama: AgentLlmProviderSpecDto(
        base_url="http://localhost:11434/v1",
        env_key=None,
        default_model="qwen2.5:3b",
        suggested_models=("qwen2.5:3b", "qwen3.5:2b", "gemma4:e4b", "llama3.2:3b"),
        note="Runs locally and privately. Install Ollama and `ollama pull` the model first.",
    ),
}


def _env(provider: AgentLlmProviderEnum, name: str) -> str:
    return os.getenv(f"{provider.value.upper()}_{name}", "").strip()


def provider_infos() -> list[AgentLlmProviderInfoModel]:
    """Thông tin các nhà cung cấp, kèm đã có API key hay chưa (không trả key)."""
    return [
        AgentLlmProviderInfoModel(
            name=provider,
            base_url=_env(provider, "BASE_URL") or spec.base_url,
            default_model=_env(provider, "MODEL") or spec.default_model,
            suggested_models=list(spec.suggested_models),
            env_key=spec.env_key,
            configured=spec.env_key is None or bool(os.getenv(spec.env_key, "").strip()),
            note=spec.note,
        )
        for provider, spec in PROVIDER_SPECS.items()
    ]


def resolve(provider: AgentLlmProviderEnum, model: str = "") -> AgentLlmTargetDto:
    """
    Chọn nhà cung cấp + model cho một request.

    Raises:
        ValueError: nhà cung cấp cần API key mà chưa cấu hình
    """
    spec = PROVIDER_SPECS[provider]
    if spec.env_key:
        api_key = os.getenv(spec.env_key, "").strip()
        if not api_key:
            raise ValueError(
                f"{spec.env_key} is not set — add it to py-server/.env and restart the server"
            )
    else:
        api_key = "ollama"  # Ollama không kiểm tra key nhưng SDK bắt buộc có
    return AgentLlmTargetDto(
        provider=provider,
        base_url=_env(provider, "BASE_URL") or spec.base_url,
        api_key=api_key,
        model=model.strip() or _env(provider, "MODEL") or spec.default_model,
    )


def stream_chat(
    target: AgentLlmTargetDto, messages: list[dict], temperature: float
) -> Iterator[str]:
    """Gọi Chat Completions dạng stream, yield từng đoạn chữ của câu trả lời."""
    from openai import OpenAI

    client = OpenAI(base_url=target.base_url, api_key=target.api_key, timeout=120, max_retries=1)
    stream = client.chat.completions.create(
        model=target.model,
        messages=messages,
        temperature=temperature,
        stream=True,
    )
    for event in stream:
        if event.choices and event.choices[0].delta.content:
            yield event.choices[0].delta.content


def describe_error(err: Exception, target: AgentLlmTargetDto) -> str:
    """Thông báo lỗi đọc được cho các lỗi thường gặp khi gọi LLM."""
    import openai

    name = f"{target.provider.value} ({target.model})"
    if isinstance(err, openai.APIConnectionError):
        hint = " — is Ollama running? Try `ollama serve`." if target.provider == AgentLlmProviderEnum.ollama else ""
        return f"Cannot connect to {target.base_url}{hint}"
    if isinstance(err, openai.AuthenticationError):
        return f"API key rejected by {name}"
    if isinstance(err, openai.RateLimitError):
        return f"Rate limit reached on {name} — wait a bit, lower top_k, or switch provider"
    if isinstance(err, openai.NotFoundError):
        return f"Model not found on {name} — check the model name (Ollama: run `ollama pull {target.model}`)"
    if isinstance(err, openai.APIStatusError):
        return f"{name} returned {err.status_code}: {err.message}"
    return f"{name} failed: {err}"
