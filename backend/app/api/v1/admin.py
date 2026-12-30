import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.security import AuthenticatedUser, require_admin
from app.db.session import get_db
from app.providers.base import ImageProvider, VideoProvider
from app.schemas.admin import (
    AdminCreditAdjustRequest,
    AdminCreditAdjustResponse,
    AdminJobListResponse,
    AdminJobRefundResponse,
    AdminLimitsUpdateRequest,
    AdminOverviewResponse,
    AdminPricingUpdateRequest,
    AdminSettingsResponse,
    AdminUserListResponse,
)
from app.services.admin_service import (
    adjust_user_credits,
    admin_refund_job,
    get_admin_overview,
    get_admin_settings,
    list_admin_jobs,
    list_admin_users,
    update_admin_limits,
    update_admin_pricing,
)
from app.services.generation_service import (
    get_image_provider,
    get_storage_service,
    get_video_provider,
)
from app.services.storage_service import StorageService

router = APIRouter(
    prefix="/admin",
    tags=["admin"],
    dependencies=[Depends(require_admin)],
)


@router.get("/overview", response_model=AdminOverviewResponse)
def read_admin_overview(
    db: Session = Depends(get_db),
    image_provider: ImageProvider = Depends(get_image_provider),
    video_provider: VideoProvider = Depends(get_video_provider),
    storage_service: StorageService = Depends(get_storage_service),
) -> AdminOverviewResponse:
    """Return system-wide users, generations, storage, limits, and provider status."""
    return get_admin_overview(
        db,
        image_provider=image_provider,
        video_provider=video_provider,
        storage_service=storage_service,
    )


@router.get("/users", response_model=AdminUserListResponse)
def read_admin_users(
    q: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> AdminUserListResponse:
    """Return paginated users with roles, balances, storage usage, and job counts."""
    return list_admin_users(db, q=q, limit=limit, offset=offset)


@router.get("/jobs", response_model=AdminJobListResponse)
def read_admin_jobs(
    status: str = Query(default="all"),
    media_type: str = Query(default="all"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> AdminJobListResponse:
    """Return generation jobs across all users."""
    return list_admin_jobs(
        db,
        status_filter=status,
        media_type=media_type,
        limit=limit,
        offset=offset,
    )


@router.post("/users/{user_id}/credits", response_model=AdminCreditAdjustResponse)
def post_admin_credit_adjustment(
    user_id: uuid.UUID,
    payload: AdminCreditAdjustRequest,
    admin_user: AuthenticatedUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminCreditAdjustResponse:
    """Adjust a user's video or image credits and write an audited credit_ledger entry."""
    return adjust_user_credits(
        db,
        admin_user=admin_user,
        target_user_id=user_id,
        payload=payload,
    )


@router.post("/jobs/{job_id}/refund", response_model=AdminJobRefundResponse)
def post_admin_job_refund(
    job_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> AdminJobRefundResponse:
    """Fail an interrupted/stuck or unrefunded failed job and issue a single exact refund."""
    return admin_refund_job(db, job_id=job_id)


@router.get("/settings", response_model=AdminSettingsResponse)
def read_admin_settings(
    db: Session = Depends(get_db),
) -> AdminSettingsResponse:
    """Return pricing rules and system daily generation/storage settings."""
    return get_admin_settings(db)


@router.patch("/pricing/{setting_key}", response_model=AdminSettingsResponse)
def patch_admin_pricing(
    setting_key: str,
    payload: AdminPricingUpdateRequest,
    db: Session = Depends(get_db),
) -> AdminSettingsResponse:
    """Update a pricing tier's credit cost or active status."""
    return update_admin_pricing(db, setting_key=setting_key, payload=payload)


@router.patch("/limits", response_model=AdminSettingsResponse)
def patch_admin_limits(
    payload: AdminLimitsUpdateRequest,
    db: Session = Depends(get_db),
) -> AdminSettingsResponse:
    """Update app-wide daily image/video limits and per-user storage cap."""
    return update_admin_limits(db, payload=payload)
