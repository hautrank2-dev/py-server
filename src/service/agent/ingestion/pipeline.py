"""Hàng đợi xử lý tài liệu nền: tách chữ → chia chunk → embedding → ghi chunk vào MongoDB.

Upload chỉ lưu file gốc + một bản ghi `queued` rồi trả về ngay; việc nặng chạy ở
một worker thread riêng (một tài liệu một lúc, để không tranh CPU với request
khác). Client hỏi lại danh sách tài liệu để thấy trạng thái đổi
queued → processing → ready | error. Server khởi động lại giữa chừng thì tài liệu
dang dở được xếp hàng lại ở lần kết nối DB đầu tiên.

File gốc nằm ở AGENT_STORAGE_DIR (mặc định py-server/storage/agent/<kb_id>/<doc_id><ext>)
để có thể xử lý lại khi đổi model embedding / cách chia chunk.
"""
import logging
import os
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from bson import ObjectId
from pymongo import ReturnDocument

from schemas.agent import AgentDocumentStatusEnum, AgentEmbeddingModelEnum
from service.agent import db as agent_db
from service.agent.ingestion import extract as agent_extract
from service.agent.ingestion import chunking as agent_chunking
from service.agent.ingestion import embedding as agent_embedding
logger = logging.getLogger(__name__)

_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="agent-ingest")


# ======================= File gốc =======================

def storage_root() -> Path:
    custom = os.getenv("AGENT_STORAGE_DIR", "").strip()
    return Path(custom) if custom else Path(__file__).resolve().parents[2] / "storage" / "agent"


def save_file(kb_id: ObjectId, doc_id: ObjectId, ext: str, raw: bytes) -> str:
    path = storage_root() / str(kb_id) / f"{doc_id}{ext}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return str(path)


def delete_file(path: str | None) -> None:
    if path:
        Path(path).unlink(missing_ok=True)


def delete_kb_files(kb_id: ObjectId) -> None:
    shutil.rmtree(storage_root() / str(kb_id), ignore_errors=True)


# ======================= Hàng đợi =======================

def bump_revision(kb_id: ObjectId) -> None:
    """Tập chunk của kho vừa đổi → cache vector (chế độ local) sẽ tải lại."""
    agent_db.get_db().knowledge_bases.update_one(
        {"_id": kb_id}, {"$inc": {"revision": 1}, "$set": {"updated_at": agent_db.now()}}
    )


def enqueue(doc_id: ObjectId) -> None:
    _executor.submit(_process_safe, doc_id)


def requeue_pending() -> None:
    """Tài liệu đang dở khi server tắt → xếp hàng lại."""
    try:
        db = agent_db.get_db()
        db.documents.update_many(
            {"status": AgentDocumentStatusEnum.processing.value},
            {"$set": {"status": AgentDocumentStatusEnum.queued.value}},
        )
        for doc in db.documents.find({"status": AgentDocumentStatusEnum.queued.value}, {"_id": 1}):
            enqueue(doc["_id"])
    except Exception:
        logger.exception("Cannot requeue pending documents")


agent_db.register_on_connect(requeue_pending)


def _process_safe(doc_id: ObjectId) -> None:
    try:
        _process(doc_id)
    except Exception as e:
        logger.exception("Ingest failed for %s", doc_id)
        try:
            agent_db.get_db().documents.update_one(
                {"_id": doc_id},
                {"$set": {
                    "status": AgentDocumentStatusEnum.error.value,
                    "error": str(e)[:500],
                    "updated_at": agent_db.now(),
                }},
            )
        except Exception:
            logger.exception("Cannot mark %s as error", doc_id)


def _process(doc_id: ObjectId) -> None:
    db = agent_db.get_db()
    # Nhận việc một cách nguyên tử: chỉ tài liệu còn `queued` mới được xử lý (tránh chạy 2 lần).
    doc = db.documents.find_one_and_update(
        {"_id": doc_id, "status": AgentDocumentStatusEnum.queued.value},
        {"$set": {
            "status": AgentDocumentStatusEnum.processing.value,
            "error": None,
            "updated_at": agent_db.now(),
        }},
        return_document=ReturnDocument.AFTER,
    )
    if doc is None:
        return
    kb = db.knowledge_bases.find_one({"_id": doc["kb_id"]})
    if kb is None:
        return

    started = time.perf_counter()
    model = AgentEmbeddingModelEnum(kb["embedding_model"])
    raw = Path(doc["storage_path"]).read_bytes()
    try:
        sections = agent_extract.extract_sections(doc["filename"], raw)
    except ValueError as ve:
        db.documents.update_one(
            {"_id": doc_id},
            {"$set": {
                "status": AgentDocumentStatusEnum.error.value,
                "error": str(ve),
                "updated_at": agent_db.now(),
            }},
        )
        return
    chunks = agent_chunking.chunk_sections(sections, kb["chunk_size"], kb["chunk_overlap"])
    vectors = agent_embedding.embed_passages([c.text for c in chunks], model)

    key = agent_db.vector_key(model)
    db.chunks.delete_many({"document_id": doc_id})
    if chunks:
        db.chunks.insert_many([
            {
                "kb_id": doc["kb_id"],
                "document_id": doc_id,
                "index": i,
                "page": chunk.page,
                "text": chunk.text,
                "n_chars": len(chunk.text),
                "embedding_model": model.value,
                "vectors": {key: vector.tolist()},
            }
            for i, (chunk, vector) in enumerate(zip(chunks, vectors))
        ])

    pages = [s.page for s in sections if s.page is not None]
    result = db.documents.update_one(
        {"_id": doc_id},
        {"$set": {
            "status": AgentDocumentStatusEnum.ready.value,
            "error": None,
            "n_pages": max(pages) if pages else None,
            "n_chars": sum(len(s.text) for s in sections),
            "n_chunks": len(chunks),
            "embedding_model": model.value,
            "chunk_size": kb["chunk_size"],
            "chunk_overlap": kb["chunk_overlap"],
            "processing_ms": round((time.perf_counter() - started) * 1000, 1),
            "updated_at": agent_db.now(),
        }},
    )
    if result.matched_count == 0:
        # Tài liệu bị xoá trong lúc đang embedding → dọn chunk vừa ghi.
        db.chunks.delete_many({"document_id": doc_id})
    bump_revision(doc["kb_id"])
