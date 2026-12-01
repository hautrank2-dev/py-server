"""Knowledge base và tài liệu: CRUD, upload, xử lý lại, xem chunk, thử Retrieval.

Một knowledge base (kho) cố định model embedding + cách chia chunk cho mọi tài
liệu bên trong — vector của các model khác nhau không so sánh được với nhau.
Đổi các tham số này thì mọi tài liệu được xử lý lại.
"""
import hashlib
from pathlib import Path

from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from schemas.agent import (
    AgentChunkInfoModel,
    AgentDocumentChunksModel,
    AgentDocumentModel,
    AgentDocumentStatusEnum,
    AgentKnowledgeBaseCreateModel,
    AgentKnowledgeBaseModel,
    AgentKnowledgeBaseUpdateModel,
    AgentKnowledgeBaseUpdateResultModel,
    AgentRetrievalModel,
    AgentSearchRequestModel,
    AgentUploadResultModel,
    AgentUploadSkipModel,
)
from service.agent import db as agent_db
from service.agent.ingestion import extract as agent_extract
from service.agent.ingestion import pipeline as agent_pipeline
from service.agent.rag import retrieval as agent_retrieval
MAX_FILES = 20
MAX_FILE_MB = 20
MAX_FILE_BYTES = MAX_FILE_MB * 1024 * 1024

REPROCESS_FIELDS = ("embedding_model", "chunk_size", "chunk_overlap")


def _check_chunking(chunk_size: int, chunk_overlap: int) -> None:
    if chunk_overlap * 2 > chunk_size:
        raise ValueError("chunk_overlap must be at most half of chunk_size")


# ======================= Chuyển bản ghi → model =======================

def _document_model(doc: dict) -> AgentDocumentModel:
    return AgentDocumentModel(
        id=str(doc["_id"]),
        kb_id=str(doc["kb_id"]),
        filename=doc["filename"],
        ext=doc["ext"],
        size=doc["size"],
        content_hash=doc["content_hash"],
        status=doc["status"],
        error=doc.get("error"),
        n_pages=doc.get("n_pages"),
        n_chars=doc.get("n_chars", 0),
        n_chunks=doc.get("n_chunks", 0),
        embedding_model=doc.get("embedding_model"),
        chunk_size=doc.get("chunk_size"),
        chunk_overlap=doc.get("chunk_overlap"),
        processing_ms=doc.get("processing_ms"),
        created_at=doc["created_at"],
        updated_at=doc["updated_at"],
    )


def _kb_stats(kb_ids: list[ObjectId]) -> dict[ObjectId, dict]:
    """Số tài liệu / số sẵn sàng / số chunk của mỗi kho (một truy vấn cho tất cả)."""
    stats = {kb_id: {"n_documents": 0, "n_ready": 0, "n_chunks": 0} for kb_id in kb_ids}
    cursor = agent_db.get_db().documents.find(
        {"kb_id": {"$in": kb_ids}}, {"kb_id": 1, "status": 1, "n_chunks": 1}
    )
    for doc in cursor:
        item = stats[doc["kb_id"]]
        item["n_documents"] += 1
        if doc["status"] == AgentDocumentStatusEnum.ready.value:
            item["n_ready"] += 1
            item["n_chunks"] += doc.get("n_chunks", 0)
    return stats


def _kb_model(kb: dict, stats: dict) -> AgentKnowledgeBaseModel:
    return AgentKnowledgeBaseModel(
        id=str(kb["_id"]),
        name=kb["name"],
        description=kb.get("description", ""),
        embedding_model=kb["embedding_model"],
        chunk_size=kb["chunk_size"],
        chunk_overlap=kb["chunk_overlap"],
        revision=kb.get("revision", 0),
        created_at=kb["created_at"],
        updated_at=kb["updated_at"],
        **stats,
    )


def _get_kb(kb_id: str) -> dict:
    db = agent_db.get_db()
    return agent_db.find_or_404(db.knowledge_bases, agent_db.oid(kb_id, "Knowledge base"), "Knowledge base")


def _get_document(doc_id: str) -> dict:
    db = agent_db.get_db()
    return agent_db.find_or_404(db.documents, agent_db.oid(doc_id, "Document"), "Document")


# ======================= Knowledge base =======================

def list_kbs() -> list[AgentKnowledgeBaseModel]:
    kbs = list(agent_db.get_db().knowledge_bases.find().sort("created_at", -1))
    stats = _kb_stats([kb["_id"] for kb in kbs])
    return [_kb_model(kb, stats[kb["_id"]]) for kb in kbs]


def get_kb(kb_id: str) -> AgentKnowledgeBaseModel:
    kb = _get_kb(kb_id)
    return _kb_model(kb, _kb_stats([kb["_id"]])[kb["_id"]])


def create_kb(body: AgentKnowledgeBaseCreateModel) -> AgentKnowledgeBaseModel:
    _check_chunking(body.chunk_size, body.chunk_overlap)
    now = agent_db.now()
    record = {
        **body.model_dump(mode="json"),
        "name": body.name.strip(),
        "revision": 0,
        "created_at": now,
        "updated_at": now,
    }
    result = agent_db.get_db().knowledge_bases.insert_one(record)
    return get_kb(str(result.inserted_id))


def update_kb(kb_id: str, body: AgentKnowledgeBaseUpdateModel) -> AgentKnowledgeBaseUpdateResultModel:
    db = agent_db.get_db()
    kb = _get_kb(kb_id)
    changes = body.model_dump(mode="json", exclude_none=True)
    merged = {**kb, **changes}
    _check_chunking(merged["chunk_size"], merged["chunk_overlap"])

    reprocess = any(field in changes and changes[field] != kb[field] for field in REPROCESS_FIELDS)
    db.knowledge_bases.update_one(
        {"_id": kb["_id"]}, {"$set": {**changes, "updated_at": agent_db.now()}}
    )

    reindexed = 0
    if reprocess:
        # Vector cũ không còn khớp (khác model hoặc khác cách cắt) → xoá rồi xử lý lại từ file gốc.
        db.chunks.delete_many({"kb_id": kb["_id"]})
        doc_ids = [d["_id"] for d in db.documents.find({"kb_id": kb["_id"]}, {"_id": 1})]
        db.documents.update_many(
            {"kb_id": kb["_id"]},
            {"$set": {
                "status": AgentDocumentStatusEnum.queued.value,
                "error": None,
                "n_chunks": 0,
                "updated_at": agent_db.now(),
            }},
        )
        agent_pipeline.bump_revision(kb["_id"])
        for doc_id in doc_ids:
            agent_pipeline.enqueue(doc_id)
        reindexed = len(doc_ids)

    return AgentKnowledgeBaseUpdateResultModel(knowledge_base=get_kb(kb_id), reindexed=reindexed)


def delete_kb(kb_id: str) -> None:
    db = agent_db.get_db()
    kb = _get_kb(kb_id)
    db.chunks.delete_many({"kb_id": kb["_id"]})
    db.documents.delete_many({"kb_id": kb["_id"]})
    db.knowledge_bases.delete_one({"_id": kb["_id"]})
    db.agents.update_many({}, {"$pull": {"knowledge_base_ids": kb["_id"]}})
    agent_pipeline.delete_kb_files(kb["_id"])
    agent_retrieval.invalidate(kb["_id"])


# ======================= Tài liệu =======================

def list_documents(kb_id: str) -> list[AgentDocumentModel]:
    kb = _get_kb(kb_id)
    cursor = agent_db.get_db().documents.find({"kb_id": kb["_id"]}).sort("created_at", -1)
    return [_document_model(doc) for doc in cursor]


def upload_documents(kb_id: str, files: list[tuple[str, bytes]]) -> AgentUploadResultModel:
    """
    Nhận file, lưu file gốc + bản ghi `queued`, xếp hàng xử lý nền. Trả về ngay.

    File lỗi (định dạng lạ, rỗng, quá lớn, trùng nội dung trong kho) bị bỏ qua kèm lý do.
    """
    db = agent_db.get_db()
    kb = _get_kb(kb_id)
    if len(files) > MAX_FILES:
        raise ValueError(f"Upload at most {MAX_FILES} files at once")

    accepted: list[AgentDocumentModel] = []
    skipped: list[AgentUploadSkipModel] = []
    for filename, raw in files:
        ext = Path(filename).suffix.lower()
        if ext not in agent_extract.SUPPORTED_EXTS:
            skipped.append(AgentUploadSkipModel(filename=filename, reason=f"Unsupported file type {ext or '(none)'}"))
            continue
        if not raw:
            skipped.append(AgentUploadSkipModel(filename=filename, reason="Empty file"))
            continue
        if len(raw) > MAX_FILE_BYTES:
            skipped.append(AgentUploadSkipModel(filename=filename, reason=f"Larger than {MAX_FILE_MB}MB"))
            continue

        doc_id = ObjectId()
        now = agent_db.now()
        record = {
            "_id": doc_id,
            "kb_id": kb["_id"],
            "filename": filename,
            "ext": ext,
            "size": len(raw),
            "content_hash": hashlib.sha256(raw).hexdigest(),
            "status": AgentDocumentStatusEnum.queued.value,
            "error": None,
            "n_pages": None,
            "n_chars": 0,
            "n_chunks": 0,
            "embedding_model": None,
            "chunk_size": None,
            "chunk_overlap": None,
            "processing_ms": None,
            "storage_path": None,
            "created_at": now,
            "updated_at": now,
        }
        try:
            db.documents.insert_one(record)
        except DuplicateKeyError:
            skipped.append(AgentUploadSkipModel(filename=filename, reason="Already in this knowledge base"))
            continue
        path = agent_pipeline.save_file(kb["_id"], doc_id, ext, raw)
        db.documents.update_one({"_id": doc_id}, {"$set": {"storage_path": path}})
        record["storage_path"] = path
        agent_pipeline.enqueue(doc_id)
        accepted.append(_document_model(record))

    return AgentUploadResultModel(documents=accepted, skipped=skipped)


def document_chunks(doc_id: str) -> AgentDocumentChunksModel:
    doc = _get_document(doc_id)
    cursor = (
        agent_db.get_db()
        .chunks.find({"document_id": doc["_id"]}, {"vectors": 0})
        .sort("index", 1)
    )
    return AgentDocumentChunksModel(
        document=_document_model(doc),
        chunks=[
            AgentChunkInfoModel(
                id=str(c["_id"]), index=c["index"], page=c.get("page"),
                n_chars=c.get("n_chars", len(c["text"])), text=c["text"],
            )
            for c in cursor
        ],
    )


def reindex_document(doc_id: str) -> AgentDocumentModel:
    """Xử lý lại một tài liệu từ file gốc với cấu hình hiện tại của kho."""
    db = agent_db.get_db()
    doc = _get_document(doc_id)
    if doc["status"] in (AgentDocumentStatusEnum.queued.value, AgentDocumentStatusEnum.processing.value):
        raise ValueError("Document is already being processed")
    db.chunks.delete_many({"document_id": doc["_id"]})
    db.documents.update_one(
        {"_id": doc["_id"]},
        {"$set": {
            "status": AgentDocumentStatusEnum.queued.value,
            "error": None,
            "n_chunks": 0,
            "updated_at": agent_db.now(),
        }},
    )
    agent_pipeline.bump_revision(doc["kb_id"])
    agent_pipeline.enqueue(doc["_id"])
    return _document_model(_get_document(doc_id))


def delete_document(doc_id: str) -> None:
    db = agent_db.get_db()
    doc = _get_document(doc_id)
    db.documents.delete_one({"_id": doc["_id"]})
    db.chunks.delete_many({"document_id": doc["_id"]})
    agent_pipeline.delete_file(doc.get("storage_path"))
    agent_pipeline.bump_revision(doc["kb_id"])


# ======================= Thử Retrieval =======================

def search_kb(kb_id: str, body: AgentSearchRequestModel) -> AgentRetrievalModel:
    kb = _get_kb(kb_id)
    return agent_retrieval.search(agent_db.get_db(), [kb], body.query, body.top_k, body.min_score)
