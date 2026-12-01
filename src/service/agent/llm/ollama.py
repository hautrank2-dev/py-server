"""LLM local qua Ollama — chạy trên máy, không cần key.

Địa chỉ: OLLAMA_BASE_URL (đã gồm /v1), hoặc AGENT_URL (địa chỉ gốc, vd http://localhost:11434).
Model mặc định: OLLAMA_MODEL, hoặc AGENT_MODEL. Chat đi qua API chuẩn OpenAI của Ollama
(xem openai_compat.py), Ollama không kiểm tra key nhưng SDK bắt buộc có.
"""
import os

from service.agent.llm import openai_compat as llm_openai_compat

DEFAULT_BASE_URL = "http://localhost:11434/v1"
API_KEY = "ollama"
CONNECT_HINT = " — is Ollama running? Try `ollama serve`."

# Model chỉ dùng để embedding — không trả lời chat được, ẩn khỏi danh sách chọn LLM.
_EMBEDDING_HINTS = ("embed", "bge-", "minilm")


def base_url() -> str:
    url = os.getenv("OLLAMA_BASE_URL", "").strip()
    if not url and os.getenv("AGENT_URL", "").strip():
        url = llm_openai_compat.normalize_url(os.environ["AGENT_URL"])
    return url or DEFAULT_BASE_URL


def default_model(fallback: str) -> str:
    return os.getenv("OLLAMA_MODEL", "").strip() or os.getenv("AGENT_MODEL", "").strip() or fallback


def list_chat_models() -> list[str]:
    """
    Model chat đang cài (đã `ollama pull`), bỏ model embedding.

    Raises:
        Exception: Ollama không chạy / sai địa chỉ
    """
    return [
        name
        for name in llm_openai_compat.list_models(base_url(), API_KEY)
        if not any(hint in name.lower() for hint in _EMBEDDING_HINTS)
    ]
