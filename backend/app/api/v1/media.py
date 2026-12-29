import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.security import AuthenticatedUser, get_current_user
from app.db.session import get_db
from app.schemas.generations import (
    MediaAssetOut,
    MediaDeleteResponse,
    MediaDownloadResponse,
    MediaListResponse,
    MediaReportRequest,
)
from app.services.generation_service import (
    delete_media_asset,
    get_media_asset,
    get_media_download,
    get_storage_service,
    list_media_assets,
    report_media_asset,
)
from app.services.storage_service import StorageService

router = APIRouter(prefix="/media", tags=["media"])


@router.get("", response_model=MediaListResponse)
def list_user_media(
    media_type: str = Query(default="all"),
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage_service: StorageService = Depends(get_storage_service),
) -> MediaListResponse:
    """List saved cloud media assets owned by the authenticated user with signed previews."""
    return list_media_assets(
        db,
        user_id=current_user.user_id,
        media_type=media_type,
        limit=limit,
        offset=offset,
        storage_service=storage_service,
    )


@router.get("/{media_id}", response_model=MediaAssetOut)
def get_user_media_item(
    media_id: uuid.UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage_service: StorageService = Depends(get_storage_service),
) -> MediaAssetOut:
    """Fetch a single private media asset owned by the authenticated user."""
    return get_media_asset(
        db,
        user_id=current_user.user_id,
        media_id=media_id,
        storage_service=storage_service,
    )


@router.get("/{media_id}/download", response_model=MediaDownloadResponse)
def sign_media_download(
    media_id: uuid.UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage_service: StorageService = Depends(get_storage_service),
) -> MediaDownloadResponse:
    """Generate a short-lived signed download URL for an owned private media asset."""
    return get_media_download(
        db,
        user_id=current_user.user_id,
        media_id=media_id,
        storage_service=storage_service,
    )


@router.delete("/{media_id}", response_model=MediaDeleteResponse)
def delete_user_media(
    media_id: uuid.UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage_service: StorageService = Depends(get_storage_service),
) -> MediaDeleteResponse:
    """Delete an owned media asset from Supabase Storage and reclaim user storage quota."""
    return delete_media_asset(
        db,
        user_id=current_user.user_id,
        media_id=media_id,
        storage_service=storage_service,
    )


@router.post("/{media_id}/report", response_model=MediaAssetOut)
def report_user_media(
    media_id: uuid.UUID,
    payload: MediaReportRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage_service: StorageService = Depends(get_storage_service),
) -> MediaAssetOut:
    """Flag a generated media asset for moderation/safety review."""
    return report_media_asset(
        db,
        user_id=current_user.user_id,
        media_id=media_id,
        reason=payload.reason,
        storage_service=storage_service,
    )
