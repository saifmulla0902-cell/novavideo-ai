from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.rate_limit import enforce_settings_rate_limit
from app.core.security import AuthenticatedUser, get_current_user
from app.db.session import get_db
from app.schemas.settings import HFTokenSaveRequest, HFTokenStatusResponse
from app.services.byok_service import (
    delete_user_hf_token,
    get_user_hf_token_status,
    save_user_hf_token,
)

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("/hf-token", response_model=HFTokenStatusResponse)
def read_hf_token_status(
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> HFTokenStatusResponse:
    """Return whether the current user has a personal Hugging Face token saved (never returns the token)."""
    return get_user_hf_token_status(db, user_id=current_user.user_id, settings=settings)


@router.put(
    "/hf-token",
    response_model=HFTokenStatusResponse,
    dependencies=[Depends(enforce_settings_rate_limit)],
)
def put_hf_token(
    payload: HFTokenSaveRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> HFTokenStatusResponse:
    """Encrypt and save the current user's personal Hugging Face Read token."""
    return save_user_hf_token(
        db,
        user_id=current_user.user_id,
        raw_token=payload.hf_token,
        settings=settings,
    )


@router.delete(
    "/hf-token",
    response_model=HFTokenStatusResponse,
    dependencies=[Depends(enforce_settings_rate_limit)],
)
def remove_hf_token(
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> HFTokenStatusResponse:
    """Delete the current user's personal Hugging Face Read token."""
    return delete_user_hf_token(db, user_id=current_user.user_id, settings=settings)
