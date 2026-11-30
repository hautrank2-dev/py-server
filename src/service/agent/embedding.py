"""Tạo embedding văn bản cho domain agent bằng sentence-transformers (chạy CPU).

Model được load lười (lần gọi đầu tự tải từ Hugging Face về ~/.cache/huggingface)
và giữ trong RAM cho các request sau. Vector luôn được L2-normalize, nên cosine
similarity chỉ còn là tích vô hướng — giống cách domain face so khuôn mặt.
"""
import threading

import numpy as np

from schemas.agent import AgentEmbeddingModelEnum, AgentEmbeddingSpecDto

EMBEDDING_SPECS: dict[AgentEmbeddingModelEnum, AgentEmbeddingSpecDto] = {
    AgentEmbeddingModelEnum.bge_base_en: AgentEmbeddingSpecDto(
        repo="BAAI/bge-base-en-v1.5",
        dim=768,
        max_seq_length=512,
        # Bất đối xứng: chỉ câu hỏi thêm instruction, chunk tài liệu giữ nguyên.
        query_prefix="Represent this sentence for searching relevant passages: ",
        passage_prefix="",
        note="Accurate English retrieval model. Adds an instruction to queries only. ~440MB, slower on CPU.",
    ),
    AgentEmbeddingModelEnum.minilm: AgentEmbeddingSpecDto(
        repo="sentence-transformers/all-MiniLM-L6-v2",
        dim=384,
        max_seq_length=256,
        query_prefix="",
        passage_prefix="",
        note="Tiny and very fast (~90MB). Symmetric: queries and passages are embedded the same way.",
    ),
}

BATCH_SIZE = 16

_models: dict = {}  # AgentEmbeddingModelEnum -> SentenceTransformer
_lock = threading.Lock()  # tránh 2 request đầu tiên cùng load một model


def _get_model(model: AgentEmbeddingModelEnum):
    with _lock:
        st = _models.get(model)
        if st is None:
            from sentence_transformers import SentenceTransformer

            st = SentenceTransformer(EMBEDDING_SPECS[model].repo, device="cpu")
            st.max_seq_length = EMBEDDING_SPECS[model].max_seq_length
            _models[model] = st
    return st


def is_loaded(model: AgentEmbeddingModelEnum) -> bool:
    """Model đã nằm trong RAM chưa."""
    return model in _models


def embed_passages(texts: list[str], model: AgentEmbeddingModelEnum) -> np.ndarray:
    """
    Embedding các chunk tài liệu.

    Returns:
        np.ndarray: ma trận (len(texts), dim) float32, mỗi hàng có độ dài 1
    """
    spec = EMBEDDING_SPECS[model]
    if not texts:
        return np.zeros((0, spec.dim), dtype=np.float32)
    vectors = _get_model(model).encode(
        [spec.passage_prefix + t for t in texts],
        batch_size=BATCH_SIZE,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=False,
    )
    return vectors.astype(np.float32)


def tokenize(text: str, model: AgentEmbeddingModelEnum) -> list[str]:
    """Các token mà model thực sự "nhìn thấy" (subword của SentencePiece / WordPiece)."""
    return _get_model(model).tokenizer.tokenize(text)


def embed_query(text: str, model: AgentEmbeddingModelEnum) -> np.ndarray:
    """Embedding câu hỏi → vector (dim,) float32 có độ dài 1."""
    spec = EMBEDDING_SPECS[model]
    vector = _get_model(model).encode(
        spec.query_prefix + text,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=False,
    )
    return vector.astype(np.float32)
