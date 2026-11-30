"""Endpoint domain agent: RAG Studio — knowledge base, agent, hội thoại, Lab.

Prefix /api được thêm ở api/__init__.py -> /api/agent/...

Mọi endpoint dùng `def` (không phải `async def`): embedding chạy CPU nặng và
pymongo là driver đồng bộ — FastAPI chạy hàm `def` trong threadpool nên không
chặn event loop.

Lỗi được chuẩn hoá thành JSON `{ "detail": ... }`:
400 dữ liệu sai · 404 không tồn tại · 502 LLM báo lỗi · 503 chưa cấu hình / mất kết nối MongoDB.
"""
from collections.abc import Callable
from typing import TypeVar

from fastapi import APIRouter, File, HTTPException, Query, Response, UploadFile
from fastapi.responses import StreamingResponse
from pymongo.errors import PyMongoError

from schemas.agent import (
    AgentConfigModel,
    AgentProfileCreateModel,
    AgentProfileModel,
    AgentProfileUpdateModel,
    AgentAskRequestModel,
    AgentAskResultModel,
    AgentChunkPreviewModel,
    AgentConversationCreateModel,
    AgentConversationDetailModel,
    AgentConversationModel,
    AgentConversationUpdateModel,
    AgentDocumentChunksModel,
    AgentDocumentModel,
    AgentEmbedRequestModel,
    AgentEmbedResultModel,
    AgentKnowledgeBaseCreateModel,
    AgentKnowledgeBaseModel,
    AgentKnowledgeBaseUpdateModel,
    AgentKnowledgeBaseUpdateResultModel,
    AgentMessageCreateModel,
    AgentOverviewModel,
    AgentRetrievalModel,
    AgentSearchRequestModel,
    AgentUploadResultModel,
)
from schemas.common import ErrorResponseModel
from service.agent import chat as agent_chat
from service.agent import config as agent_config
from service.agent import db as agent_db
from service.agent import kb as agent_kb
from service.agent import lab as agent_lab
from service.agent import profiles as agent_profiles

ERROR_RESPONSES = {
    code: {"model": ErrorResponseModel} for code in (400, 404, 500, 502, 503)
}

router = APIRouter(prefix="/agent", tags=["agent"], responses=ERROR_RESPONSES)

T = TypeVar("T")


def _run(fn: Callable[..., T], *args) -> T:
    """Gọi service và đổi exception nghiệp vụ thành HTTP status tương ứng."""
    try:
        return fn(*args)
    except agent_db.NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except agent_db.DatabaseNotConfiguredError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except PyMongoError as e:
        raise HTTPException(status_code=503, detail=f"MongoDB error: {e}")
    except agent_chat.LlmCallError as e:
        raise HTTPException(status_code=502, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")


def _read_files(files: list[UploadFile]) -> list[tuple[str, bytes]]:
    # Đọc dư 1 byte để service nhận ra file vượt giới hạn mà không phải đọc hết file.
    return [
        (f.filename or "untitled", f.file.read(agent_kb.MAX_FILE_BYTES + 1)) for f in files
    ]


def _sse_response(events) -> StreamingResponse:
    return StreamingResponse(
        events,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ======================= Tổng quan =======================

@router.get("/config", response_model=AgentConfigModel)
def config_endpoint():
    """Model embedding, provider LLM (đã có key chưa), trạng thái MongoDB, giới hạn upload."""
    return agent_config.config()


@router.get("/overview", response_model=AgentOverviewModel)
def overview_endpoint():
    """Trạng thái DB + số lượng kho / tài liệu / chunk / agent / hội thoại."""
    return _run(agent_config.overview)


# ======================= Knowledge base =======================

@router.get("/knowledge-bases", response_model=list[AgentKnowledgeBaseModel])
def list_kbs_endpoint():
    return _run(agent_kb.list_kbs)


@router.post("/knowledge-bases", response_model=AgentKnowledgeBaseModel, status_code=201)
def create_kb_endpoint(body: AgentKnowledgeBaseCreateModel):
    """Tạo kho. Model embedding + cách chia chunk áp dụng cho mọi tài liệu trong kho."""
    return _run(agent_kb.create_kb, body)


@router.get("/knowledge-bases/{kb_id}", response_model=AgentKnowledgeBaseModel)
def get_kb_endpoint(kb_id: str):
    return _run(agent_kb.get_kb, kb_id)


@router.patch("/knowledge-bases/{kb_id}", response_model=AgentKnowledgeBaseUpdateResultModel)
def update_kb_endpoint(kb_id: str, body: AgentKnowledgeBaseUpdateModel):
    """Đổi `embedding_model` / `chunk_size` / `chunk_overlap` → mọi tài liệu được xử lý lại."""
    return _run(agent_kb.update_kb, kb_id, body)


@router.delete("/knowledge-bases/{kb_id}", status_code=204)
def delete_kb_endpoint(kb_id: str):
    """Xoá kho cùng tài liệu, chunk, file gốc; gỡ kho khỏi các agent đang dùng."""
    _run(agent_kb.delete_kb, kb_id)
    return Response(status_code=204)


@router.post("/knowledge-bases/{kb_id}/search", response_model=AgentRetrievalModel)
def search_kb_endpoint(kb_id: str, body: AgentSearchRequestModel):
    """Thử Retrieval trong một kho — không gọi LLM."""
    return _run(agent_kb.search_kb, kb_id, body)


# ======================= Tài liệu =======================

@router.get("/knowledge-bases/{kb_id}/documents", response_model=list[AgentDocumentModel])
def list_documents_endpoint(kb_id: str):
    return _run(agent_kb.list_documents, kb_id)


@router.post(
    "/knowledge-bases/{kb_id}/documents", response_model=AgentUploadResultModel, status_code=202
)
def upload_documents_endpoint(
    kb_id: str,
    files: list[UploadFile] = File(..., description="One or more pdf / docx / xlsx / txt / md files"),
):
    """
    Nhận file và trả về ngay (202). Tách chữ / chia chunk / embedding chạy nền —
    hỏi lại danh sách tài liệu để theo dõi `status`.
    """
    return _run(agent_kb.upload_documents, kb_id, _read_files(files))


@router.get("/documents/{document_id}/chunks", response_model=AgentDocumentChunksModel)
def document_chunks_endpoint(document_id: str):
    """Mọi chunk của tài liệu — đúng các đoạn được embedding và đưa vào prompt."""
    return _run(agent_kb.document_chunks, document_id)


@router.post("/documents/{document_id}/reindex", response_model=AgentDocumentModel, status_code=202)
def reindex_document_endpoint(document_id: str):
    """Xử lý lại tài liệu từ file gốc với cấu hình hiện tại của kho."""
    return _run(agent_kb.reindex_document, document_id)


@router.delete("/documents/{document_id}", status_code=204)
def delete_document_endpoint(document_id: str):
    _run(agent_kb.delete_document, document_id)
    return Response(status_code=204)


# ======================= Agent =======================

@router.get("/agents", response_model=list[AgentProfileModel])
def list_agents_endpoint():
    return _run(agent_profiles.list_agents)


@router.post("/agents", response_model=AgentProfileModel, status_code=201)
def create_agent_endpoint(body: AgentProfileCreateModel):
    return _run(agent_profiles.create_agent, body)


@router.get("/agents/{agent_id}", response_model=AgentProfileModel)
def get_agent_endpoint(agent_id: str):
    return _run(agent_profiles.get_agent, agent_id)


@router.patch("/agents/{agent_id}", response_model=AgentProfileModel)
def update_agent_endpoint(agent_id: str, body: AgentProfileUpdateModel):
    return _run(agent_profiles.update_agent, agent_id, body)


@router.delete("/agents/{agent_id}", status_code=204)
def delete_agent_endpoint(agent_id: str):
    """Xoá agent cùng mọi hội thoại của nó (kho tài liệu giữ nguyên)."""
    _run(agent_profiles.delete_agent, agent_id)
    return Response(status_code=204)


@router.post("/agents/{agent_id}/ask", response_model=AgentAskResultModel)
def ask_agent_endpoint(agent_id: str, body: AgentAskRequestModel):
    """
    Hỏi một câu và nhận câu trả lời JSON đầy đủ, **không lưu hội thoại**.

    Endpoint để tích hợp agent vào ứng dụng khác (backend gọi backend).
    """
    return _run(agent_chat.ask, agent_id, body)


# ======================= Hội thoại =======================

@router.get("/conversations", response_model=list[AgentConversationModel])
def list_conversations_endpoint(
    agent_id: str | None = Query(None, description="Only conversations of this agent"),
    limit: int = Query(50, ge=1, le=200),
):
    """Hội thoại mới cập nhật nhất trước."""
    return _run(agent_chat.list_conversations, agent_id, limit)


@router.post("/conversations", response_model=AgentConversationModel, status_code=201)
def create_conversation_endpoint(body: AgentConversationCreateModel):
    return _run(agent_chat.create_conversation, body)


@router.get("/conversations/{conversation_id}", response_model=AgentConversationDetailModel)
def get_conversation_endpoint(conversation_id: str):
    """Hội thoại kèm mọi tin nhắn (câu trả lời có nguồn, prompt và thời gian trong `meta`)."""
    return _run(agent_chat.get_conversation, conversation_id)


@router.patch("/conversations/{conversation_id}", response_model=AgentConversationModel)
def rename_conversation_endpoint(conversation_id: str, body: AgentConversationUpdateModel):
    return _run(agent_chat.rename_conversation, conversation_id, body.title)


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation_endpoint(conversation_id: str):
    _run(agent_chat.delete_conversation, conversation_id)
    return Response(status_code=204)


@router.post(
    "/conversations/{conversation_id}/messages",
    responses={
        200: {
            "content": {"text/event-stream": {}},
            "description": "SSE: message → context → delta… → done (on LLM failure: error, then done)",
        }
    },
)
def send_message_endpoint(conversation_id: str, body: AgentMessageCreateModel):
    """
    Gửi câu hỏi và stream câu trả lời bằng Server-Sent Events. Câu hỏi và câu
    trả lời (kèm nguồn, prompt, thời gian) được lưu vào MongoDB.
    """
    return _sse_response(_run(agent_chat.send_message, conversation_id, body.content))


# ======================= Lab =======================

@router.post("/chunk-preview", response_model=AgentChunkPreviewModel)
def chunk_preview_endpoint(
    file: UploadFile = File(..., description="A single pdf / docx / xlsx / txt / md file"),
    chunk_size: int = Query(800, ge=200, le=4000),
    chunk_overlap: int = Query(150, ge=0, le=2000),
):
    """Chunking Lab — chia chunk thử một file, không embedding, không lưu."""
    filename, raw = _read_files([file])[0]
    return _run(agent_lab.preview_chunks, filename, raw, chunk_size, chunk_overlap)


@router.post("/embed", response_model=AgentEmbedResultModel)
def embed_endpoint(body: AgentEmbedRequestModel):
    """Embedding Lab — token, vector đầy đủ và ma trận cosine của 1–8 câu."""
    return _run(agent_lab.embed_texts, body)
