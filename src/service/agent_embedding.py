"""Tạo embedding văn bản cho domain agent bằng sentence-transformers (chạy CPU).

Model được load lười (lần gọi đầu tự tải từ Hugging Face về ~/.cache/huggingface)
và giữ trong RAM cho các request sau. Vector luôn được L2-normalize, nên cosine
similarity chỉ còn là tích vô hướng — giống cách domain face so khuôn mặt.
"""
import threading

import numpy as np

from schemas.agent import EmbeddingModelEnum, EmbeddingSpecDto

EMBEDDING_SPECS: dict[EmbeddingModelEnum, EmbeddingSpecDto] = {
    EmbeddingModelEnum.bge_m3: EmbeddingSpecDto(
        repo="BAAI/bge-m3",
        dim=1024,
        query_prefix="",
        passage_prefix="",
        note="Đa ngôn ngữ, tốt với tiếng Việt. Tải ~2.3GB lần đầu, chậm hơn trên CPU.",
    ),
    EmbeddingModelEnum.e5_small: EmbeddingSpecDto(
        repo="intfloat/multilingual-e5-small",
        dim=384,
        query_prefix="query: ",
        passage_prefix="passage: ",
        note="Nhẹ (~470MB), nhanh. Cần prefix query:/passage: — model bất đối xứng.",
    ),
}

# Chunk ~800 ký tự ≈ 200–300 token; phần dài hơn giới hạn này bị cắt khi embed.
MAX_SEQ_LENGTH = 512
BATCH_SIZE = 16

_models: dict = {}  # EmbeddingModelEnum -> SentenceTransformer
_lock = threading.Lock()  # tránh 2 request đầu tiên cùng load một model


def _get_model(model: EmbeddingModelEnum):
    with _lock:
        st = _models.get(model)
        if st is None:
            from sentence_transformers import SentenceTransformer

            st = SentenceTransformer(EMBEDDING_SPECS[model].repo, device="cpu")
            st.max_seq_length = MAX_SEQ_LENGTH
            _models[model] = st
    return st


def is_loaded(model: EmbeddingModelEnum) -> bool:
    """Model đã nằm trong RAM chưa."""
    return model in _models


def embed_passages(texts: list[str], model: EmbeddingModelEnum) -> np.ndarray:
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


def tokenize(text: str, model: EmbeddingModelEnum) -> list[str]:
    """Các token mà model thực sự "nhìn thấy" (subword của SentencePiece / WordPiece)."""
    return _get_model(model).tokenizer.tokenize(text)


def embed_query(text: str, model: EmbeddingModelEnum) -> np.ndarray:
    """Embedding câu hỏi → vector (dim,) float32 có độ dài 1."""
    spec = EMBEDDING_SPECS[model]
    vector = _get_model(model).encode(
        spec.query_prefix + text,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=False,
    )
    return vector.astype(np.float32)
