from fastapi import APIRouter

from app.api.v1.admin import router as admin_router
from app.api.v1.auth import router as auth_router
from app.api.v1.credits import router as credits_router
from app.api.v1.generations import router as generations_router
from app.api.v1.health import router as health_router
from app.api.v1.history import router as history_router
from app.api.v1.media import router as media_router
from app.api.v1.projects import router as projects_router
from app.api.v1.prompts import router as prompts_router
from app.api.v1.settings import router as settings_router

api_v1_router = APIRouter()
api_v1_router.include_router(health_router)
api_v1_router.include_router(auth_router)
api_v1_router.include_router(credits_router)
api_v1_router.include_router(generations_router)
api_v1_router.include_router(media_router)
api_v1_router.include_router(projects_router)
api_v1_router.include_router(history_router)
api_v1_router.include_router(prompts_router)
api_v1_router.include_router(settings_router)
api_v1_router.include_router(admin_router)
