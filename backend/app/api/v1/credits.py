from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.security import AuthenticatedUser, get_current_user
from app.db.session import get_db
from app.schemas.credits import (
    CreditHistoryResponse,
    CreditsBalanceResponse,
    PricingListResponse,
)
from app.services.credit_service import (
    get_credit_balances,
    get_credit_history,
    get_pricing_catalog,
)

router = APIRouter(prefix="/credits", tags=["credits"])


@router.get("/balance", response_model=CreditsBalanceResponse)
def read_credits_balance(
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CreditsBalanceResponse:
    """Return authenticated user's separate video/image credit balances and app daily usage."""
    return get_credit_balances(db, current_user.user_id)


@router.get("/history", response_model=CreditHistoryResponse)
def read_credits_history(
    wallet_type: Literal["video", "image"] | None = Query(default=None),
    entry_type: Literal[
        "signup_grant", "daily_reset", "reserve", "refund", "admin_adjustment"
    ]
    | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CreditHistoryResponse:
    """Return authenticated user's credit transaction ledger."""
    return get_credit_history(
        db,
        current_user.user_id,
        wallet_type=wallet_type,
        entry_type=entry_type,
        limit=limit,
        offset=offset,
    )


@router.get("/pricing", response_model=PricingListResponse)
def read_credits_pricing(db: Session = Depends(get_db)) -> PricingListResponse:
    """Return authoritative backend pricing schedule."""
    return get_pricing_catalog(db)
