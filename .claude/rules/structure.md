---
paths:
  - "src/**/*.py"
  - "scripts/**/*.py"
---

# Cấu trúc tầng `service/` và `schemas/`

## Một domain = một file, dài quá thì thành folder

- Mỗi domain/media có **đúng một file** ở mỗi tầng: `api/image.py`, `service/image.py`, `schemas/image.py`.
- Khi file đó **dài quá (~400 dòng) hoặc gánh nhiều trách nhiệm**, đổi thành **package cùng tên** và tách theo trách nhiệm — không tạo file phẳng có prefix kiểu `service/agent_db.py`, `service/agent_kb.py`.
- Hiện tại:

  ```
  src/
  ├── api/              # router: luôn 1 file / domain (agent.py, face.py, hls.py, image.py)
  ├── service/
  │   ├── face.py  hls.py  image.py
  │   └── agent/        # RAG Studio — quá lớn nên tách package
  │       ├── db.py  document.py  embedding.py  ingest.py  kb.py
  │       └── retrieval.py  llm.py  chat.py  profiles.py  lab.py  config.py
  └── schemas/
      ├── common.py  face.py  image.py
      └── agent/        # enums, dto, config, knowledge_base, document,
                        # retrieval, profile, conversation, lab
  ```

- Không gộp 2 domain vào cùng package; không tách domain nhỏ thành folder khi chưa cần.

## Import trong package service

- Import module con kèm **alias có prefix domain** để call site giữ nguyên, rõ nguồn gốc và không đụng tên biến (vd biến `document`):

  ```python
  from service.agent import db as agent_db
  from service.agent import retrieval as agent_retrieval

  agent_db.collection(...)
  ```

- Mỗi module con một dòng import, không gộp `from service.agent import db, kb`.

## Schemas dạng package

- Mọi type của domain đã tách package có **prefix tên domain** + suffix loại: `AgentKnowledgeBaseModel`, `AgentDocumentStatusEnum`, `AgentChunkDto`.
- Type mô tả chính thực thể domain dùng tên con rõ nghĩa thay vì lặp prefix: entity agent là `AgentProfileModel` (không phải `AgentAgentModel`).
- Mỗi file trong package một nhóm (enums / dto / theo thực thể). File con import từ file anh em (`from schemas.agent.enums import ...`), tránh import vòng.
- `schemas/<domain>/__init__.py` **re-export toàn bộ** type; tầng `api`/`service` import từ package: `from schemas.agent import AgentKnowledgeBaseModel`.
- Đổi tên type làm đổi tên component trong OpenAPI (không đổi JSON). Kiểm tra client `../util4us/src/types/` nếu có sinh type từ OpenAPI.

## Sau khi refactor cấu trúc

- Dùng `git mv` để giữ lịch sử.
- Cập nhật mọi đường dẫn trong docstring, `docs/` và `scripts/`.
- Kiểm tra: `.venv/Scripts/python.exe -m compileall -q src scripts`, rồi import app (`cd src && python -c "import main"`) và gọi thử vài endpoint bằng `fastapi.testclient` (dùng `MONGODB_URI=mongomock://` cho domain agent).
