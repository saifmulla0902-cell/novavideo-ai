from fastapi import APIRouter

from app.api.v1.auth import router as auth_router
from app.api.v1.credits import router as credits_router
from app.api.v1.generations import router as generations_router
from app.api.v1.health import router as health_router

api_v1_router = APIRouter()
api_v1_router.include_router(health_router)
api_v1_router.include_router(auth_router)
api_v1_router.include_router(credits_router)
api_v1_router.include_router(generations_router)
