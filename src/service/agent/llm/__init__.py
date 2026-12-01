"""LLM cho bước Generation của RAG — chọn provider rồi chuyển sang module xử lý riêng.

openai_compat.py  Groq, Gemini, OpenRouter và server ngoài (`custom`): API chuẩn OpenAI
ollama.py         LLM local (AGENT_URL / AGENT_MODEL), cũng qua API chuẩn OpenAI
claude.py         Claude của Anthropic qua SDK `anthropic` (ANTHROPIC_API_KEY)

API key chỉ đọc từ biến môi trường (py-server/.env), không bao giờ nhận từ client.
Có thể ghi đè từng nhà cung cấp: <PROVIDER>_MODEL (vd GROQ_MODEL), <PROVIDER>_BASE_URL.
Provider `custom` là server ngoài bất kỳ: URL + model lưu theo từng agent,
key (nếu cần) đọc từ CUSTOM_API_KEY.
"""
import os
from collections.abc import Callable, Iterator

from schemas.agent import (
    AgentLlmModelsModel,
    AgentLlmProviderEnum,
    AgentLlmProviderInfoModel,
    AgentLlmProviderSpecDto,
    AgentLlmTargetDto,
    AgentLlmToolDto,
    AgentToolOutcomeDto,
)
from service.agent.llm import claude as llm_claude
from service.agent.llm import ollama as llm_ollama
from service.agent.llm import openai_compat as llm_openai_compat

# Model mặc định của Groq / Gemini / OpenRouter là lựa chọn free tại thời điểm viết — danh sách
# free đổi thường xuyên, kiểm tra lại trên trang của nhà cung cấp nếu bị lỗi "model not found".
PROVIDER_SPECS: dict[AgentLlmProviderEnum, AgentLlmProviderSpecDto] = {
    AgentLlmProviderEnum.anthropic: AgentLlmProviderSpecDto(
        base_url=llm_claude.BASE_URL,
        env_key="ANTHROPIC_API_KEY",
        default_model=llm_claude.DEFAULT_MODEL,
        suggested_models=llm_claude.MODELS,
        note="Claude by Anthropic: Opus is the most capable, Haiku the fastest and cheapest. "
        "Paid per token; temperature is not used.",
    ),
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
        base_url=llm_ollama.DEFAULT_BASE_URL,
        env_key=None,
        default_model="qwen2.5:3b",
        suggested_models=("qwen3:4b", "qwen2.5:3b", "qwen3.5:2b", "gemma4:e4b", "llama3.2:3b"),
        note="Runs locally and privately. Install Ollama and `ollama pull` the model first.",
    ),
    AgentLlmProviderEnum.custom: AgentLlmProviderSpecDto(
        base_url="",
        env_key=None,
        default_model="",
        suggested_models=(),
        note="Any OpenAI-compatible server (another Ollama, vLLM, LM Studio…). "
        "If it needs a key, put it in CUSTOM_API_KEY in py-server/.env.",
    ),
}

normalize_url = llm_openai_compat.normalize_url
MAX_TOOL_ROUNDS = 6  # số lượt gọi tool tối đa cho một câu trả lời (tránh lặp vô hạn)


def _base_url(provider: AgentLlmProviderEnum) -> str:
    if provider == AgentLlmProviderEnum.ollama:
        return llm_ollama.base_url()
    url = os.getenv(f"{provider.value.upper()}_BASE_URL", "").strip()
    return url or PROVIDER_SPECS[provider].base_url


def _default_model(provider: AgentLlmProviderEnum) -> str:
    spec_default = PROVIDER_SPECS[provider].default_model
    if provider == AgentLlmProviderEnum.ollama:
        return llm_ollama.default_model(spec_default)
    return os.getenv(f"{provider.value.upper()}_MODEL", "").strip() or spec_default


def provider_infos() -> list[AgentLlmProviderInfoModel]:
    """Thông tin các nhà cung cấp, kèm đã có API key hay chưa (không trả key)."""
    return [
        AgentLlmProviderInfoModel(
            name=provider,
            base_url=_base_url(provider),
            default_model=_default_model(provider),
            suggested_models=list(spec.suggested_models),
            env_key=spec.env_key,
            configured=spec.env_key is None or bool(os.getenv(spec.env_key, "").strip()),
            note=spec.note,
        )
        for provider, spec in PROVIDER_SPECS.items()
    ]


def resolve(provider: AgentLlmProviderEnum, model: str = "", base_url: str = "") -> AgentLlmTargetDto:
    """
    Chọn nhà cung cấp + model cho một request.

    Raises:
        ValueError: nhà cung cấp cần API key mà chưa cấu hình; provider custom thiếu URL / model
    """
    if provider == AgentLlmProviderEnum.custom:
        if not model.strip():
            raise ValueError("External LLM needs a model name")
        return AgentLlmTargetDto(
            provider=provider,
            base_url=normalize_url(base_url),
            api_key=os.getenv("CUSTOM_API_KEY", "").strip() or "none",  # SDK bắt buộc có key
            model=model.strip(),
        )

    spec = PROVIDER_SPECS[provider]
    if spec.env_key:
        api_key = os.getenv(spec.env_key, "").strip()
        if not api_key:
            raise ValueError(
                f"{spec.env_key} is not set — add it to py-server/.env and restart the server"
            )
    else:
        api_key = llm_ollama.API_KEY
    return AgentLlmTargetDto(
        provider=provider,
        base_url=_base_url(provider),
        api_key=api_key,
        model=model.strip() or _default_model(provider),
    )


def list_models(provider: AgentLlmProviderEnum, base_url: str = "") -> AgentLlmModelsModel:
    """
    Model chat đang có. Ollama / custom hỏi thẳng server (GET /models) nên luôn khớp với
    `ollama pull`; nhà cung cấp cloud (kể cả Claude) trả danh sách gợi ý có sẵn.
    Lỗi kết nối trả trong `error` thay vì raise — form vẫn cho nhập tay tên model.
    """
    if provider not in (AgentLlmProviderEnum.ollama, AgentLlmProviderEnum.custom):
        return AgentLlmModelsModel(
            provider=provider,
            base_url=_base_url(provider),
            models=list(PROVIDER_SPECS[provider].suggested_models),
        )

    try:
        url = normalize_url(base_url) if provider == AgentLlmProviderEnum.custom else _base_url(provider)
    except ValueError as e:
        return AgentLlmModelsModel(provider=provider, base_url=base_url, models=[], error=str(e))
    try:
        if provider == AgentLlmProviderEnum.ollama:
            models = llm_ollama.list_chat_models()
        else:
            models = llm_openai_compat.list_models(url, os.getenv("CUSTOM_API_KEY", "").strip())
    except Exception as e:  # server tắt, sai URL, không phải API OpenAI…
        return AgentLlmModelsModel(
            provider=provider, base_url=url, models=[], error=f"Cannot list models at {url}: {e}"
        )
    return AgentLlmModelsModel(provider=provider, base_url=url, models=models)


def stream_chat(
    target: AgentLlmTargetDto,
    messages: list[dict],
    temperature: float,
    tools: list[AgentLlmToolDto] | None = None,
    execute: Callable[[str, dict], AgentToolOutcomeDto] | None = None,
) -> Iterator[tuple[str, dict]]:
    """
    Stream câu trả lời: ("delta", {text})… `messages` theo dạng OpenAI (role system / user /
    assistant). Có `tools` + `execute` thì LLM được gọi tool: mỗi lời gọi phát
    ("tool_start", {tool, input}) rồi ("tool_result", AgentToolCallModel JSON).
    """
    tools = tools or []
    if target.provider == AgentLlmProviderEnum.anthropic:
        # Claude không dùng temperature.
        return llm_claude.stream_chat(target, messages, tools, execute, MAX_TOOL_ROUNDS)
    return llm_openai_compat.stream_chat(
        target, messages, temperature, tools, execute, MAX_TOOL_ROUNDS
    )


def describe_error(err: Exception, target: AgentLlmTargetDto) -> str:
    """Thông báo lỗi đọc được cho các lỗi thường gặp khi gọi LLM."""
    if target.provider == AgentLlmProviderEnum.anthropic:
        return llm_claude.describe_error(err, target)
    hint = llm_ollama.CONNECT_HINT if target.provider == AgentLlmProviderEnum.ollama else ""
    return llm_openai_compat.describe_error(err, target, hint)
