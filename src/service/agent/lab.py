"""Lab: thử chia chunk và thử embedding mà không lưu gì — để học từng bước của RAG."""
import time

import numpy as np

from schemas.agent import (
    AgentChunkInfoModel,
    AgentChunkPreviewModel,
    AgentEmbedRequestModel,
    AgentEmbedResultModel,
    AgentEmbedVectorModel,
)
from service.agent.ingestion import extract as agent_extract
from service.agent.ingestion import chunking as agent_chunking
from service.agent.ingestion import embedding as agent_embedding
from service.agent import kb as agent_kb
def preview_chunks(
    filename: str, raw: bytes, chunk_size: int, chunk_overlap: int
) -> AgentChunkPreviewModel:
    """
    Chia chunk thử một file, không embedding và không lưu.

    Raises:
        ValueError: file rỗng / quá lớn / không đọc được / tham số chunk sai
    """
    if chunk_overlap * 2 > chunk_size:
        raise ValueError("chunk_overlap must be at most half of chunk_size")
    if not raw:
        raise ValueError("Empty file")
    if len(raw) > agent_kb.MAX_FILE_BYTES:
        raise ValueError(f"File is larger than {agent_kb.MAX_FILE_MB}MB")
    sections = agent_extract.extract_sections(filename, raw)
    chunks = agent_chunking.chunk_sections(sections, chunk_size, chunk_overlap)
    pages = [s.page for s in sections if s.page is not None]
    return AgentChunkPreviewModel(
        filename=filename,
        n_pages=max(pages) if pages else None,
        n_chars=sum(len(s.text) for s in sections),
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        chunks=[
            AgentChunkInfoModel(index=i, page=c.page, n_chars=len(c.text), text=c.text)
            for i, c in enumerate(chunks)
        ],
    )


def embed_texts(req: AgentEmbedRequestModel) -> AgentEmbedResultModel:
    """
    Embedding vài câu, trả vector đầy đủ, token và ma trận cosine giữa mọi cặp.

    Raises:
        ValueError: có câu rỗng
    """
    texts = [t.strip() for t in req.texts]
    if not all(texts):
        raise ValueError("Texts must not be empty")

    spec = agent_embedding.EMBEDDING_SPECS[req.model]
    prefix = spec.query_prefix if req.kind == "query" else spec.passage_prefix
    started = time.perf_counter()
    if req.kind == "query":
        matrix = np.vstack([agent_embedding.embed_query(t, req.model) for t in texts])
    else:
        matrix = agent_embedding.embed_passages(texts, req.model)
    elapsed = round((time.perf_counter() - started) * 1000, 1)
    similarity = matrix @ matrix.T  # mọi hàng có độ dài 1 → cosine giữa mọi cặp

    vectors = []
    for text, vector in zip(texts, matrix):
        tokens = agent_embedding.tokenize(prefix + text, req.model)
        vectors.append(
            AgentEmbedVectorModel(
                text=text,
                input=prefix + text,
                tokens=tokens[:128],
                n_tokens=len(tokens),
                norm=round(float(np.linalg.norm(vector)), 4),
                vector=[round(float(x), 4) for x in vector],
            )
        )
    return AgentEmbedResultModel(
        model=req.model,
        dim=spec.dim,
        elapsed_ms=elapsed,
        vectors=vectors,
        similarity=[[round(float(x), 4) for x in row] for row in similarity],
    )
