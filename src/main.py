import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from api import api_router
from web import router as web_pages

# API key LLM, MongoDB… (domain agent) đọc từ py-server/.env nếu có — xem .env.example
load_dotenv(Path(__file__).resolve().parents[1] / ".env")

# Thư mục public/ ở gốc project: file trong đó được phục vụ ngay từ "/" (giống FE)
PUBLIC_DIR = Path(__file__).resolve().parent.parent / "public"

# Chặn sớm request quá lớn (theo Content-Length) trước khi parse multipart; env MAX_REQUEST_MB
MAX_REQUEST_MB = int(os.getenv("MAX_REQUEST_MB", "100"))

app = FastAPI(title="Media Server")


# Khai báo TRƯỚC CORS: middleware thêm sau nằm ngoài, nên CORS vẫn gắn header cho response 413.
@app.middleware("http")
async def limit_request_size(request: Request, call_next):
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > MAX_REQUEST_MB * 1024 * 1024:
        return JSONResponse(
            status_code=413,
            content={"detail": f"Request too large (max {MAX_REQUEST_MB} MB)"},
        )
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    # Không dùng cookie/auth -> không cần credentials (bật lên thì Starlette phản chiếu Origin)
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    # Cho JS khác origin (vd Next.js :8080) đọc được tên file trả về
    expose_headers=["Content-Disposition"],
)

# Tài nguyên tĩnh (CSS/JS) cho trang demo
app.mount("/static", StaticFiles(directory=web_pages.STATIC_DIR), name="static")

# API + trang web demo
app.include_router(api_router)
app.include_router(web_pages.router)


@app.get("/health")
def health():
    return {"status": "ok"}


# public/video/a.mp4 -> /video/a.mp4. Mount sau cùng để không che các route ở trên.
app.mount("/", StaticFiles(directory=PUBLIC_DIR), name="public")
