from dataclasses import dataclass
from functools import lru_cache
import uuid

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.models import UserRole
from app.db.session import get_db

bearer_scheme = HTTPBearer(auto_error=False)
ALLOWED_JWT_ALGS = {"ES256", "RS256", "HS256"}


@dataclass(frozen=True)
class AuthenticatedUser:
    user_id: uuid.UUID
    email: str
    full_name: str | None
    avatar_url: str | None
    auth_provider: str


@lru_cache(maxsize=4)
def _get_jwks_client(jwks_url: str) -> PyJWKClient:
    return PyJWKClient(jwks_url, cache_jwk_set=True, lifespan=3600)


def decode_supabase_jwt(token: str, settings: Settings) -> dict:
    """Verify and decode a Supabase JWT using JWKS (ES256/RS256) or HS256 secret."""
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token header.",
        ) from exc

    alg = header.get("alg")
    if alg not in ALLOWED_JWT_ALGS:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unsupported authentication token algorithm.",
        )

    supabase_url = settings.effective_supabase_url
    decode_kwargs: dict = {
        "algorithms": [alg],
        "audience": "authenticated",
    }
    if supabase_url:
        decode_kwargs["issuer"] = f"{supabase_url}/auth/v1"

    if alg in {"ES256", "RS256"}:
        if not supabase_url:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Supabase URL must be configured for JWKS JWT verification.",
            )
        jwks_url = f"{supabase_url}/auth/v1/.well-known/jwks.json"
        try:
            signing_key = _get_jwks_client(jwks_url).get_signing_key_from_jwt(token)
            key = signing_key.key
        except jwt.PyJWTError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Unable to verify token signing key.",
            ) from exc
    else:
        if not settings.SUPABASE_JWT_SECRET or not settings.SUPABASE_JWT_SECRET.strip():
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Symmetric JWT verification is not configured.",
            )
        key = settings.SUPABASE_JWT_SECRET.strip()

    try:
        claims = jwt.decode(token, key, **decode_kwargs)
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
        ) from exc

    return claims


def extract_authenticated_user(claims: dict) -> AuthenticatedUser:
    """Extract trusted user identity strictly from verified JWT claims."""
    sub = claims.get("sub")
    if not sub:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token missing subject.",
        )
    try:
        user_id = uuid.UUID(str(sub))
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token subject is not a valid UUID.",
        ) from exc

    email = claims.get("email")
    if not email or not isinstance(email, str):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token missing email claim.",
        )

    user_meta = claims.get("user_metadata") or {}
    if not isinstance(user_meta, dict):
        user_meta = {}
    app_meta = claims.get("app_metadata") or {}
    if not isinstance(app_meta, dict):
        app_meta = {}

    full_name = user_meta.get("full_name") or user_meta.get("name")
    avatar_url = user_meta.get("avatar_url") or user_meta.get("picture")
    auth_provider = str(app_meta.get("provider") or "google")

    return AuthenticatedUser(
        user_id=user_id,
        email=email.strip().lower(),
        full_name=str(full_name).strip() if full_name else None,
        avatar_url=str(avatar_url).strip() if avatar_url else None,
        auth_provider=auth_provider,
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    settings: Settings = Depends(get_settings),
) -> AuthenticatedUser:
    """FastAPI dependency enforcing verified Supabase JWT authentication."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided.",
        )

    claims = decode_supabase_jwt(credentials.credentials, settings)
    return extract_authenticated_user(claims)


def require_admin(
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AuthenticatedUser:
    """FastAPI dependency enforcing admin role stored in database."""
    admin_role = db.scalar(
        select(UserRole).where(
            UserRole.user_id == current_user.user_id,
            UserRole.role == "admin",
        )
    )
    if admin_role is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required.",
        )
    return current_user
