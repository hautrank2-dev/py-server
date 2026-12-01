"""Kết nối MongoDB của domain agent, tạo index và các helper dùng chung.

Biến môi trường (file py-server/.env):
- MONGODB_URI: chuỗi kết nối, vd `mongodb+srv://user:pass@cluster0.xxx.mongodb.net`
  (Atlas free M0) hoặc `mongodb://localhost:27017`. Dùng `mongomock://` để chạy thử
  hoàn toàn trong RAM, không cần cài MongoDB (mất dữ liệu khi restart server).
- MONGODB_DB: tên database, mặc định `ai4us_agent`.
- AGENT_VECTOR_SEARCH: `local` (mặc định) hoặc `atlas` — xem service/agent/rag/retrieval.py.

Collections: knowledge_bases, documents, chunks, agents, conversations, messages.
Client được tạo lười ở lần gọi đầu; kết nối lỗi thì lần gọi sau thử lại.
"""
import os
import threading
from collections.abc import Callable
from datetime import datetime, timezone

from bson import ObjectId
from bson.errors import InvalidId
from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.database import Database

from schemas.agent import (
    AgentDatabaseStatusModel,
    AgentEmbeddingModelEnum,
    AgentVectorSearchModeEnum,
)

DEFAULT_DB_NAME = "ai4us_agent"

_lock = threading.Lock()
_db: Database | None = None
_on_connect: list[Callable[[], None]] = []


class DatabaseNotConfiguredError(RuntimeError):
    """Chưa có MONGODB_URI — API trả 503."""


class NotFoundError(LookupError):
    """Không tìm thấy bản ghi (hoặc id sai định dạng) — API trả 404."""


# ======================= Cấu hình =======================

def _uri() -> str:
    return os.getenv("MONGODB_URI", "").strip()


def db_name() -> str:
    return os.getenv("MONGODB_DB", "").strip() or DEFAULT_DB_NAME


def vector_mode() -> AgentVectorSearchModeEnum:
    value = os.getenv("AGENT_VECTOR_SEARCH", "").strip().lower()
    return AgentVectorSearchModeEnum.atlas if value == "atlas" else AgentVectorSearchModeEnum.local


def atlas_index_name(model: AgentEmbeddingModelEnum) -> str:
    """Tên Vector Search index trên Atlas cho một model, vd `chunks_bge_base_en`."""
    prefix = os.getenv("AGENT_ATLAS_INDEX_PREFIX", "").strip() or "chunks_"
    return f"{prefix}{vector_key(model)}"


def vector_key(model: AgentEmbeddingModelEnum) -> str:
    """Tên field con chứa vector của model trong chunk: `vectors.<key>`.

    Mỗi model một field riêng vì Vector Search index của Atlas cố định số chiều
    theo đường dẫn field (bge-base-en 768 chiều, minilm 384 chiều).
    """
    return model.value.replace("-", "_")


def vector_path(model: AgentEmbeddingModelEnum) -> str:
    return f"vectors.{vector_key(model)}"


# ======================= Kết nối =======================

def register_on_connect(callback: Callable[[], None]) -> None:
    """Đăng ký việc cần làm ngay sau lần kết nối đầu (vd xếp lại hàng tài liệu dang dở)."""
    _on_connect.append(callback)


def _ensure_indexes(db: Database) -> None:
    db.knowledge_bases.create_index([("created_at", DESCENDING)])
    db.documents.create_index([("kb_id", ASCENDING), ("created_at", DESCENDING)])
    # Cùng một file (theo nội dung) chỉ có một bản trong mỗi kho.
    db.documents.create_index([("kb_id", ASCENDING), ("content_hash", ASCENDING)], unique=True)
    db.documents.create_index([("status", ASCENDING)])
    db.chunks.create_index([("kb_id", ASCENDING), ("embedding_model", ASCENDING)])
    db.chunks.create_index([("document_id", ASCENDING), ("index", ASCENDING)])
    db.agents.create_index([("updated_at", DESCENDING)])
    db.conversations.create_index([("agent_id", ASCENDING), ("updated_at", DESCENDING)])
    db.conversations.create_index([("updated_at", DESCENDING)])
    db.messages.create_index([("conversation_id", ASCENDING), ("created_at", ASCENDING)])
    db.data_sources.create_index([("updated_at", DESCENDING)])


def get_db() -> Database:
    """
    Database của domain agent (tạo client + index ở lần gọi đầu).

    Raises:
        DatabaseNotConfiguredError: chưa đặt MONGODB_URI
        pymongo.errors.PyMongoError: không kết nối được
    """
    global _db
    with _lock:
        if _db is not None:
            return _db
        uri = _uri()
        if not uri:
            raise DatabaseNotConfiguredError(
                "MONGODB_URI is not set — add it to py-server/.env "
                "(or MONGODB_URI=mongomock:// for an in-memory demo) and restart the server"
            )
        if uri.startswith("mongomock://"):
            import mongomock

            client = mongomock.MongoClient(tz_aware=True)
        else:
            client = MongoClient(
                uri, serverSelectionTimeoutMS=5000, appname="ai4us-agent", tz_aware=True
            )
        db = client[db_name()]
        _ensure_indexes(db)  # lệnh đầu tiên chạm server — URI sai sẽ lỗi ở đây
        _db = db

    for callback in _on_connect:
        threading.Thread(target=callback, name="agent-on-connect", daemon=True).start()
    return db


def status() -> AgentDatabaseStatusModel:
    """Trạng thái kết nối để hiện trên UI (không bao giờ ném lỗi)."""
    uri = _uri()
    mode = "none" if not uri else "mongomock" if uri.startswith("mongomock://") else "mongodb"
    base = {"database": db_name(), "mode": mode, "vector_search": vector_mode()}
    if not uri:
        return AgentDatabaseStatusModel(
            configured=False, connected=False, error="MONGODB_URI is not set", **base
        )
    try:
        db = get_db()
        if mode == "mongodb":
            db.command("ping")
        return AgentDatabaseStatusModel(configured=True, connected=True, **base)
    except Exception as e:
        return AgentDatabaseStatusModel(
            configured=True, connected=False, error=str(e)[:300], **base
        )


# ======================= Helper =======================

def now() -> datetime:
    return datetime.now(timezone.utc)


def oid(value: str, what: str = "Item") -> ObjectId:
    """Chuỗi id từ URL → ObjectId; sai định dạng coi như không tồn tại."""
    try:
        return ObjectId(value)
    except (InvalidId, TypeError):
        raise NotFoundError(f"{what} not found")


def find_or_404(collection, _id: ObjectId, what: str, projection: dict | None = None) -> dict:
    doc = collection.find_one({"_id": _id}, projection)
    if doc is None:
        raise NotFoundError(f"{what} not found")
    return doc
