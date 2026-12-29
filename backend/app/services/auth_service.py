from datetime import datetime, timezone
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import AuthenticatedUser
from app.db.models import CreditLedger, CreditWallet, Profile, Project, UserRole
from app.schemas.auth import (
    AuthSyncResponse,
    AuthUserStateResponse,
    DefaultProjectOut,
    ProfileOut,
    WalletOut,
    WalletsSummaryOut,
)
from app.services.credit_service import (
    DAILY_IMAGE_CREDITS,
    DAILY_VIDEO_CREDITS,
    RESET_INTERVAL,
    apply_due_reset_to_wallet,
)


def _load_user_state(db: Session, user_id: uuid.UUID) -> AuthUserStateResponse | None:
    profile = db.get(Profile, user_id)
    if profile is None:
        return None

    roles = list(
        db.scalars(
            select(UserRole.role).where(UserRole.user_id == user_id).order_by(UserRole.role)
        )
    )
    wallets = list(
        db.scalars(select(CreditWallet).where(CreditWallet.user_id == user_id))
    )
    wallet_by_type = {w.wallet_type: w for w in wallets}
    video_wallet = wallet_by_type.get("video")
    image_wallet = wallet_by_type.get("image")

    if video_wallet is None or image_wallet is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="User credit wallets are incomplete.",
        )

    default_project = db.scalar(
        select(Project).where(Project.user_id == user_id, Project.is_default.is_(True))
    )

    return AuthUserStateResponse(
        profile=ProfileOut.model_validate(profile),
        roles=roles or ["user"],
        wallets=WalletsSummaryOut(
            video=WalletOut.model_validate(video_wallet),
            image=WalletOut.model_validate(image_wallet),
        ),
        default_project=(
            DefaultProjectOut.model_validate(default_project) if default_project else None
        ),
    )


def get_authenticated_user_state(db: Session, user_id: uuid.UUID) -> AuthUserStateResponse:
    """Fetch the authenticated user's profile, roles, wallets, and default project."""
    state = _load_user_state(db, user_id)
    if state is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Profile not initialized yet. Call POST /api/v1/auth/sync.",
        )
    return state


def sync_authenticated_user(db: Session, auth_user: AuthenticatedUser) -> AuthSyncResponse:
    """
    Synchronize a Supabase-authenticated user.

    On first login ONLY: create profile, default user role, 20 video + 20 image
    wallets with individual 24-hour reset cycle, initial ledger grants, and
    "My First Project".

    Returning logins update profile metadata / last_login_at ONLY and NEVER
    reset credit balances or cycle timestamps.
    """
    now = datetime.now(timezone.utc)
    existing_profile = db.get(Profile, auth_user.user_id)

    if existing_profile is None:
        next_reset = now + RESET_INTERVAL
        try:
            profile = Profile(
                id=auth_user.user_id,
                email=auth_user.email,
                full_name=auth_user.full_name,
                avatar_url=auth_user.avatar_url,
                auth_provider=auth_user.auth_provider,
                storage_used_bytes=0,
                signup_cycle_anchor=now,
                last_login_at=now,
            )
            db.add(profile)
            db.flush()

            db.add(UserRole(user_id=auth_user.user_id, role="user"))

            video_wallet = CreditWallet(
                user_id=auth_user.user_id,
                wallet_type="video",
                balance=DAILY_VIDEO_CREDITS,
                daily_allowance=DAILY_VIDEO_CREDITS,
                cycle_started_at=now,
                next_reset_at=next_reset,
            )
            image_wallet = CreditWallet(
                user_id=auth_user.user_id,
                wallet_type="image",
                balance=DAILY_IMAGE_CREDITS,
                daily_allowance=DAILY_IMAGE_CREDITS,
                cycle_started_at=now,
                next_reset_at=next_reset,
            )
            db.add_all([video_wallet, image_wallet])
            db.flush()

            db.add_all(
                [
                    CreditLedger(
                        user_id=auth_user.user_id,
                        wallet_id=video_wallet.id,
                        wallet_type="video",
                        entry_type="signup_grant",
                        amount_delta=DAILY_VIDEO_CREDITS,
                        balance_after=DAILY_VIDEO_CREDITS,
                        idempotency_key=f"signup_grant:{auth_user.user_id}:video",
                        description="Initial 20 daily video credits on first login",
                    ),
                    CreditLedger(
                        user_id=auth_user.user_id,
                        wallet_id=image_wallet.id,
                        wallet_type="image",
                        entry_type="signup_grant",
                        amount_delta=DAILY_IMAGE_CREDITS,
                        balance_after=DAILY_IMAGE_CREDITS,
                        idempotency_key=f"signup_grant:{auth_user.user_id}:image",
                        description="Initial 20 daily image credits on first login",
                    ),
                ]
            )

            db.add(
                Project(
                    user_id=auth_user.user_id,
                    title="My First Project",
                    description="Default workspace project for generated creations.",
                    is_default=True,
                )
            )
            db.commit()
            state = _load_user_state(db, auth_user.user_id)
            assert state is not None
            return AuthSyncResponse(**state.model_dump(), first_login_created=True)
        except IntegrityError:
            # Concurrent first-login race resolved cleanly without resetting credits
            db.rollback()
            existing_profile = db.get(Profile, auth_user.user_id)
            if existing_profile is None:
                raise

    # Returning login: update metadata & login timestamp only; only apply reset if 24h elapsed
    existing_profile.email = auth_user.email
    if auth_user.full_name is not None:
        existing_profile.full_name = auth_user.full_name
    if auth_user.avatar_url is not None:
        existing_profile.avatar_url = auth_user.avatar_url
    existing_profile.last_login_at = now

    wallets = list(
        db.scalars(
            select(CreditWallet)
            .where(CreditWallet.user_id == auth_user.user_id)
            .with_for_update()
        )
    )
    for wallet in wallets:
        apply_due_reset_to_wallet(db, wallet, now)

    db.commit()

    state = _load_user_state(db, auth_user.user_id)
    assert state is not None
    return AuthSyncResponse(**state.model_dump(), first_login_created=False)
