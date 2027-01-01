from datetime import datetime, timezone
import re
import uuid

from fastapi import HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.crypto import BYOKNotConfiguredError, decrypt_secret, encrypt_secret
from app.db.models import Profile, UserProviderToken
from app.schemas.settings import HFTokenStatusResponse

HF_PROVIDER_KEY = "huggingface"
_HF_TOKEN_SHAPE_RE = re.compile(r"^hf_[A-Za-z0-9_-]{8,240}$")


def validate_hf_token_format(raw_token: str) -> str:
    """Validate basic Hugging Face Read token shape without echoing the secret."""
    cleaned = (raw_token or "").strip()
    if not _HF_TOKEN_SHAPE_RE.fullmatch(cleaned):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "Invalid Hugging Face token format. Paste a valid Hugging Face Read token "
                "starting with 'hf_' (no spaces or extra text)."
            ),
        )
    return cleaned


def has_user_hf_token(db: Session, *, user_id: uuid.UUID) -> bool:
    """Return True if this user has a stored personal Hugging Face token row."""
    row_id = db.scalar(
        select(UserProviderToken.id).where(
            UserProviderToken.user_id == user_id,
            UserProviderToken.provider == HF_PROVIDER_KEY,
        )
    )
    return row_id is not None


def get_user_hf_token_status(
    db: Session,
    *,
    user_id: uuid.UUID,
    settings: Settings,
) -> HFTokenStatusResponse:
    """Return boolean status ONLY — never decrypts or sends any token characters to frontend."""
    row = db.scalar(
        select(UserProviderToken).where(
            UserProviderToken.user_id == user_id,
            UserProviderToken.provider == HF_PROVIDER_KEY,
        )
    )
    return HFTokenStatusResponse(
        has_hf_token=row is not None,
        encryption_configured=settings.has_byok_encryption,
        updated_at=row.updated_at if row is not None else None,
    )


def save_user_hf_token(
    db: Session,
    *,
    user_id: uuid.UUID,
    raw_token: str,
    settings: Settings,
) -> HFTokenStatusResponse:
    """Encrypt and store a personal Hugging Face Read token strictly scoped to current user."""
    profile = db.get(Profile, user_id)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User profile not initialized yet. Sync your account first.",
        )

    cleaned = validate_hf_token_format(raw_token)
    try:
        ciphertext = encrypt_secret(cleaned, settings)
    except BYOKNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    now = datetime.now(timezone.utc)
    existing = db.scalar(
        select(UserProviderToken).where(
            UserProviderToken.user_id == user_id,
            UserProviderToken.provider == HF_PROVIDER_KEY,
        )
    )
    if existing is None:
        row = UserProviderToken(
            user_id=user_id,
            provider=HF_PROVIDER_KEY,
            encrypted_token=ciphertext,
            created_at=now,
            updated_at=now,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        saved_at = row.updated_at
    else:
        existing.encrypted_token = ciphertext
        existing.updated_at = now
        db.commit()
        db.refresh(existing)
        saved_at = existing.updated_at

    return HFTokenStatusResponse(
        has_hf_token=True,
        encryption_configured=settings.has_byok_encryption,
        updated_at=saved_at,
    )


def delete_user_hf_token(
    db: Session,
    *,
    user_id: uuid.UUID,
    settings: Settings,
) -> HFTokenStatusResponse:
    """Delete this user's stored personal Hugging Face token cleanly."""
    db.execute(
        delete(UserProviderToken).where(
            UserProviderToken.user_id == user_id,
            UserProviderToken.provider == HF_PROVIDER_KEY,
        )
    )
    db.commit()
    return HFTokenStatusResponse(
        has_hf_token=False,
        encryption_configured=settings.has_byok_encryption,
        updated_at=None,
    )


def get_user_decrypted_hf_token(
    db: Session,
    *,
    user_id: uuid.UUID,
    settings: Settings,
) -> str | None:
    """Backend-only helper to decrypt user's stored Hugging Face token for their own job."""
    row = db.scalar(
        select(UserProviderToken).where(
            UserProviderToken.user_id == user_id,
            UserProviderToken.provider == HF_PROVIDER_KEY,
        )
    )
    if row is None:
        return None
    return decrypt_secret(row.encrypted_token, settings)
