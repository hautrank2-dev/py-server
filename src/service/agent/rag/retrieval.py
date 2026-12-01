"""Retrieval: tìm các chunk gần nghĩa nhất với câu hỏi trong một hoặc nhiều kho.

Hai chế độ (biến AGENT_VECTOR_SEARCH):

- `local` (mặc định, chạy với mọi MongoDB): tải toàn bộ vector của kho về RAM một
  lần thành ma trận numpy, cache theo `revision` của kho (revision tăng mỗi khi
  chunk của kho thay đổi). Mỗi câu hỏi chỉ còn một phép nhân ma trận — brute-force,
  chính xác tuyệt đối, đủ nhanh tới vài trăm nghìn chunk.
- `atlas`: để MongoDB Atlas tìm bằng `$vectorSearch` (index HNSW, xấp xỉ) — cần tạo
  Vector Search index trước, xem scripts/create_atlas_vector_indexes.py. Dữ liệu
  không phải tải về server Python.

Các kho dùng model embedding khác nhau thì câu hỏi được embedding riêng cho từng
model. Điểm cosine của 2 model khác thang đo nên trộn chung chỉ mang tính tham khảo.
"""
import threading
import time
from collections import defaultdict

import numpy as np
from bson import ObjectId
from pymongo.database import Database

from schemas.agent import (
    AgentChunkHitModel,
    AgentEmbeddingModelEnum,
    AgentKbIndexDto,
    AgentRetrievalModel,
    AgentVectorSearchModeEnum,
)
from service.agent.rag import clock as agent_clock
from service.agent import db as agent_db
from service.agent.ingestion import embedding as agent_embedding

_lock = threading.Lock()
_cache: dict[str, AgentKbIndexDto] = {}


def invalidate(kb_id: ObjectId) -> None:
    with _lock:
        _cache.pop(str(kb_id), None)


def _ms(started: float) -> float:
    return (time.perf_counter() - started) * 1000


def _local_index(db: Database, kb: dict) -> AgentKbIndexDto:
    key = str(kb["_id"])
    revision = kb.get("revision", 0)
    with _lock:
        cached = _cache.get(key)
    if cached is not None and cached.revision == revision:
        return cached

    model = AgentEmbeddingModelEnum(kb["embedding_model"])
    vector_key = agent_db.vector_key(model)
    chunk_ids: list[ObjectId] = []
    rows: list[list[float]] = []
    cursor = db.chunks.find(
        {"kb_id": kb["_id"], "embedding_model": model.value},
        {"_id": 1, agent_db.vector_path(model): 1},
    )
    for chunk in cursor:
        vector = chunk.get("vectors", {}).get(vector_key)
        if vector:
            chunk_ids.append(chunk["_id"])
            rows.append(vector)

    dim = agent_embedding.EMBEDDING_SPECS[model].dim
    matrix = np.asarray(rows, dtype=np.float32) if rows else np.zeros((0, dim), np.float32)
    index = AgentKbIndexDto(revision=revision, matrix=matrix, chunk_ids=chunk_ids)
    with _lock:
        _cache[key] = index
    return index


def _search_local(
    db: Database, kbs: list[dict], query: np.ndarray, top_k: int
) -> tuple[list[tuple[float, ObjectId, dict]], int]:
    candidates: list[tuple[float, ObjectId, dict]] = []
    n_chunks = 0
    for kb in kbs:
        index = _local_index(db, kb)
        n_chunks += len(index.chunk_ids)
        if not index.chunk_ids:
            continue
        scores = index.matrix @ query  # vector đã chuẩn hoá → tích vô hướng = cosine
        k = min(top_k, len(scores))
        top = np.argpartition(-scores, k - 1)[:k]
        candidates.extend((float(scores[row]), index.chunk_ids[row], kb) for row in top)
    return candidates, n_chunks


def _search_atlas(
    db: Database,
    kbs: list[dict],
    model: AgentEmbeddingModelEnum,
    query: np.ndarray,
    top_k: int,
) -> list[tuple[float, ObjectId, dict]]:
    kb_by_id = {kb["_id"]: kb for kb in kbs}
    pipeline = [
        {
            "$vectorSearch": {
                "index": agent_db.atlas_index_name(model),
                "path": agent_db.vector_path(model),
                "queryVector": query.tolist(),
                "numCandidates": max(100, top_k * 20),  # HNSW xét nhiều ứng viên hơn để bớt sai
                "limit": top_k,
                "filter": {"kb_id": {"$in": list(kb_by_id)}},
            }
        },
        {"$project": {"_id": 1, "kb_id": 1, "score": {"$meta": "vectorSearchScore"}}},
    ]
    # Atlas chuẩn hoá điểm cosine về 0..1: score = (1 + cos) / 2 → đổi lại cosine thật.
    return [
        (2 * row["score"] - 1, row["_id"], kb_by_id[row["kb_id"]])
        for row in db.chunks.aggregate(pipeline)
    ]


def search(
    db: Database, kbs: list[dict], query: str, top_k: int, min_score: float
) -> AgentRetrievalModel:
    """
    Tìm top-k chunk trên các kho, lọc theo `min_score`, xếp theo cosine giảm dần.

    Args:
        db (Database): database agent
        kbs (list[dict]): bản ghi knowledge_bases (cần _id, name, embedding_model, revision)
        query (str): câu hỏi
        top_k (int): số chunk lấy ra
        min_score (float): ngưỡng cosine tối thiểu

    Returns:
        AgentRetrievalModel: hits kèm thời gian từng bước
    """
    started = time.perf_counter()
    mode = agent_db.vector_mode()
    by_model: dict[AgentEmbeddingModelEnum, list[dict]] = defaultdict(list)
    for kb in kbs:
        by_model[AgentEmbeddingModelEnum(kb["embedding_model"])].append(kb)

    candidates: list[tuple[float, ObjectId, dict]] = []
    embed_ms = 0.0
    search_ms = 0.0
    n_chunks = 0
    for model, group in by_model.items():
        step = time.perf_counter()
        vector = agent_embedding.embed_query(agent_clock.expand_relative_dates(query), model)
        embed_ms += _ms(step)

        step = time.perf_counter()
        if mode == AgentVectorSearchModeEnum.atlas:
            candidates.extend(_search_atlas(db, group, model, vector, top_k))
        else:
            found, counted = _search_local(db, group, vector, top_k)
            candidates.extend(found)
            n_chunks += counted
        search_ms += _ms(step)

    candidates.sort(key=lambda item: item[0], reverse=True)
    candidates = [c for c in candidates if c[0] >= min_score][:top_k]

    # Chỉ đọc nội dung của các chunk thắng cuộc — vector không cần gửi về.
    chunk_docs = {
        doc["_id"]: doc
        for doc in db.chunks.find(
            {"_id": {"$in": [c[1] for c in candidates]}}, {"vectors": 0}
        )
    }
    filenames = {
        doc["_id"]: doc["filename"]
        for doc in db.documents.find(
            {"_id": {"$in": list({d["document_id"] for d in chunk_docs.values()})}},
            {"filename": 1},
        )
    }

    hits: list[AgentChunkHitModel] = []
    for score, chunk_id, kb in candidates:
        chunk = chunk_docs.get(chunk_id)
        if chunk is None:  # chunk vừa bị xoá giữa 2 bước
            continue
        hits.append(
            AgentChunkHitModel(
                rank=len(hits) + 1,
                kb_id=str(kb["_id"]),
                kb_name=kb["name"],
                document_id=str(chunk["document_id"]),
                filename=filenames.get(chunk["document_id"], "?"),
                chunk_id=str(chunk_id),
                chunk_index=chunk["index"],
                page=chunk.get("page"),
                text=chunk["text"],
                score=round(score, 4),
            )
        )

    return AgentRetrievalModel(
        mode=mode,
        models=list(by_model),
        n_chunks=n_chunks,
        embed_ms=round(embed_ms, 1),
        search_ms=round(search_ms, 1),
        elapsed_ms=round(_ms(started), 1),
        hits=hits,
    )
