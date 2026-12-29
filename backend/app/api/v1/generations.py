from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.security import AuthenticatedUser, get_current_user
from app.db.session import get_db
from app.schemas.credits import QuoteRequest, QuoteResponse
from app.services.credit_service import quote_generation

router = APIRouter(prefix="/generations", tags=["generations"])


@router.post("/quote", response_model=QuoteResponse)
def create_generation_quote(
    payload: QuoteRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> QuoteResponse:
    """Calculate backend credit cost, affordability, and app-wide quota status."""
    return quote_generation(db, current_user.user_id, payload)
