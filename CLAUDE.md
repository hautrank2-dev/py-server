# py-server — project context

@.claude/rules/global.md
@.claude/rules/structure.md

## What it is

FastAPI media server cho client Next.js `../util4us`: xử lý ảnh (convert, remove bg),
face search trên S3/MinIO, HLS video demo và RAG Studio (domain `agent`, MongoDB).
Trả lời bằng tiếng Việt. Giữ nguyên các thay đổi chưa commit không liên quan.

## Stack

Python 3.13 (venv `.venv`), FastAPI, Pydantic v2, pymongo, sentence-transformers,
Pillow, rembg, insightface, openai + anthropic (gọi LLM). Docker dùng Python 3.12. Không có test runner.

## Rules

- Mọi rule nằm trong `.claude/rules/` (không dùng `.agents/`):
  - `global.md`: style, import, quy ước API, schemas, môi trường, docs & git.
  - `structure.md`: cách chia file/folder ở `service/` và `schemas/`, prefix domain.
- Thêm rule mới thành file riêng trong `.claude/rules/` và import ở đầu file này.

## Docs

- API từng domain: `docs/api/<domain>.md` — cập nhật khi đổi API.
- Kiến trúc RAG: `docs/rag-guide.md`.

## Verification

```
.venv/Scripts/python.exe -m compileall -q src scripts
cd src && ../.venv/Scripts/python.exe -c "import main"
```

Chạy dev: `python run.py` (uvicorn `--app-dir src --reload`).
