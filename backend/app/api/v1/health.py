from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.config import Settings, get_settings

router = APIRouter(tags=["system"])


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    environment: str


class ReadinessResponse(BaseModel):
    database_configured: bool
    supabase_auth_configured: bool
    image_provider_configured: bool
    video_provider_configured: bool
    provider_message: str


@router.get("/health", response_model=HealthResponse)
def health_check(settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Return service liveness metadata."""
    return HealthResponse(
        status="ok",
        service=settings.APP_NAME,
        version=settings.APP_VERSION,
        environment=settings.APP_ENV,
    )


@router.get("/system/readiness", response_model=ReadinessResponse)
def system_readiness(settings: Settings = Depends(get_settings)) -> ReadinessResponse:
    """Report truthful configuration status without exposing secrets."""
    any_provider_ready = settings.has_image_provider or settings.has_video_provider
    provider_message = (
        "At least one AI generation provider is configured."
        if any_provider_ready
        else "AI generation provider is not configured yet."
    )
    return ReadinessResponse(
        database_configured=settings.has_database,
        supabase_auth_configured=settings.has_supabase_auth,
        image_provider_configured=settings.has_image_provider,
        video_provider_configured=settings.has_video_provider,
        provider_message=provider_message,
    )
