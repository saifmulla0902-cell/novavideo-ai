import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.security import AuthenticatedUser, get_current_user
from app.db.session import get_db
from app.schemas.generations import GenerationListResponse, GenerationStatusResponse
from app.services.generation_service import (
    get_generation_job,
    get_storage_service,
    list_generation_jobs,
)
from app.services.storage_service import StorageService

router = APIRouter(prefix="/history", tags=["history"])


@router.get("", response_model=GenerationListResponse)
def list_history(
    media_type: str = Query(default="all"),
    status_filter: str = Query(default="all", alias="status"),
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage_service: StorageService = Depends(get_storage_service),
) -> GenerationListResponse:
    """List user generation history with status and media type filters."""
    return list_generation_jobs(
        db,
        user_id=current_user.user_id,
        media_type=media_type,
        status_filter=status_filter,
        limit=limit,
        offset=offset,
        storage_service=storage_service,
    )


@router.get("/{job_id}", response_model=GenerationStatusResponse)
def get_history_item(
    job_id: uuid.UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage_service: StorageService = Depends(get_storage_service),
) -> GenerationStatusResponse:
    """Retrieve a specific generation history item owned by the user."""
    return get_generation_job(
        db,
        user_id=current_user.user_id,
        job_id=job_id,
        storage_service=storage_service,
    )
