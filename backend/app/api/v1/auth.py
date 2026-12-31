from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.rate_limit import enforce_auth_sync_rate_limit
from app.core.security import AuthenticatedUser, get_current_user
from app.db.session import get_db
from app.schemas.auth import AuthSyncResponse, AuthUserStateResponse
from app.services.auth_service import get_authenticated_user_state, sync_authenticated_user

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/me", response_model=AuthUserStateResponse)
def read_auth_me(
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AuthUserStateResponse:
    """Return the authenticated user's profile, roles, and credit wallets."""
    return get_authenticated_user_state(db, current_user.user_id)


@router.post(
    "/sync",
    response_model=AuthSyncResponse,
    dependencies=[Depends(enforce_auth_sync_rate_limit)],
)
def sync_auth_user(
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AuthSyncResponse:
    """Sync verified user from Supabase JWT; initialize wallets on first login only."""
    return sync_authenticated_user(db, current_user)
