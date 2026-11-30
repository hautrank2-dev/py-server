from fastapi import APIRouter

from api import agent, face, hls, image

# Router tổng của tầng API, mọi endpoint đều dưới prefix /api
api_router = APIRouter(prefix="/api")
api_router.include_router(image.router)
api_router.include_router(face.router)
api_router.include_router(hls.router)
api_router.include_router(agent.router)
