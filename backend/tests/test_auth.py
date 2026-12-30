from datetime import datetime, timedelta, timezone
import uuid

import jwt
import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.core.security import AuthenticatedUser, require_admin
from app.db.base import Base
from app.db.models import CreditLedger, CreditWallet, Profile, UserRole
from app.db.session import get_db
from app.main import create_app

TEST_JWT_SECRET = "test-super-secret-hs256-key-with-at-least-32-bytes"
TEST_SUPABASE_URL = "https://exampleproject.supabase.co"


def make_test_jwt(
    user_id: uuid.UUID,
    email: str,
    full_name: str = "Test User",
    avatar_url: str = "https://example.com/avatar.png",
    secret: str = TEST_JWT_SECRET,
    aud: str = "authenticated",
    alg: str = "HS256",
    exp_delta: timedelta = timedelta(hours=1),
) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "aud": aud,
        "iss": f"{TEST_SUPABASE_URL}/auth/v1",
        "iat": int(now.timestamp()),
        "exp": int((now + exp_delta).timestamp()),
        "email": email,
        "app_metadata": {"provider": "google"},
        "user_metadata": {
            "full_name": full_name,
            "avatar_url": avatar_url,
        },
    }
    return jwt.encode(payload, secret, algorithm=alg)


@pytest.fixture()
def test_ctx():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_sqlite_fks(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    test_settings = Settings(
        _env_file=None,
        SUPABASE_URL=TEST_SUPABASE_URL,
        SUPABASE_PUBLISHABLE_KEY="sb_publishable_test",
        SUPABASE_JWT_SECRET=TEST_JWT_SECRET,
        DATABASE_URL="sqlite://",
    )

    app = create_app()
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: test_settings

    @app.get("/api/v1/_test/admin-only")
    def _admin_only_probe(_admin: AuthenticatedUser = Depends(require_admin)):
        return {"ok": True}

    client = TestClient(app)
    yield client, TestingSessionLocal

    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def test_auth_endpoints_require_valid_jwt(test_ctx) -> None:
    client, _ = test_ctx

    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.post("/api/v1/auth/sync").status_code == 401

    user_id = uuid.uuid4()
    bad_sig_token = make_test_jwt(user_id, "a@example.com", secret="wrong-secret-000000000000000000000")
    assert (
        client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {bad_sig_token}"}
        ).status_code
        == 401
    )

    expired_token = make_test_jwt(
        user_id, "a@example.com", exp_delta=timedelta(minutes=-5)
    )
    assert (
        client.post(
            "/api/v1/auth/sync", headers={"Authorization": f"Bearer {expired_token}"}
        ).status_code
        == 401
    )

    wrong_aud_token = make_test_jwt(user_id, "a@example.com", aud="anon")
    assert (
        client.post(
            "/api/v1/auth/sync", headers={"Authorization": f"Bearer {wrong_aud_token}"}
        ).status_code
        == 401
    )


def test_first_login_creates_profile_wallets_and_default_project(test_ctx) -> None:
    client, SessionLocal = test_ctx
    user_a = uuid.uuid4()
    token_a = make_test_jwt(
        user_a,
        "Alice@Example.com",
        full_name="Alice Creator",
        avatar_url="https://lh3.googleusercontent.com/alice.png",
    )

    # Calling /me before /sync returns 404
    pre_me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token_a}"})
    assert pre_me.status_code == 404

    # First login sync
    sync_res = client.post("/api/v1/auth/sync", headers={"Authorization": f"Bearer {token_a}"})
    assert sync_res.status_code == 200
    data = sync_res.json()

    assert data["first_login_created"] is True
    assert data["profile"]["id"] == str(user_a)
    assert data["profile"]["email"] == "alice@example.com"
    assert data["profile"]["full_name"] == "Alice Creator"
    assert data["profile"]["avatar_url"] == "https://lh3.googleusercontent.com/alice.png"
    assert data["roles"] == ["user"]
    assert data["wallets"]["video"]["balance"] == 20
    assert data["wallets"]["image"]["balance"] == 20
    assert data["default_project"]["title"] == "My First Project"
    assert data["default_project"]["is_default"] is True

    # /auth/me matches
    me_res = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token_a}"})
    assert me_res.status_code == 200
    assert me_res.json()["wallets"]["video"]["balance"] == 20
    assert me_res.json()["wallets"]["image"]["balance"] == 20

    # Ledger recorded signup_grant once for each wallet
    with SessionLocal() as db:
        ledger_rows = list(
            db.scalars(select(CreditLedger).where(CreditLedger.user_id == user_a))
        )
        assert len(ledger_rows) == 2
        assert {row.wallet_type for row in ledger_rows} == {"video", "image"}
        assert all(row.entry_type == "signup_grant" and row.amount_delta == 20 for row in ledger_rows)


def test_returning_login_does_not_reset_wallets(test_ctx) -> None:
    client, SessionLocal = test_ctx
    user_a = uuid.uuid4()
    token_a = make_test_jwt(user_a, "alice@example.com")

    first = client.post("/api/v1/auth/sync", headers={"Authorization": f"Bearer {token_a}"})
    assert first.status_code == 200
    initial_reset_at = first.json()["wallets"]["video"]["next_reset_at"]

    # Simulate spent credits and an earlier login timestamp before returning login
    earlier_login = datetime.now(timezone.utc) - timedelta(hours=3)
    with SessionLocal() as db:
        profile = db.scalar(select(Profile).where(Profile.id == user_a))
        video_wallet = db.scalar(
            select(CreditWallet).where(
                CreditWallet.user_id == user_a, CreditWallet.wallet_type == "video"
            )
        )
        image_wallet = db.scalar(
            select(CreditWallet).where(
                CreditWallet.user_id == user_a, CreditWallet.wallet_type == "image"
            )
        )
        assert profile is not None and video_wallet is not None and image_wallet is not None
        profile.last_login_at = earlier_login
        video_wallet.balance = 10
        image_wallet.balance = 5
        db.commit()

    # Returning login with updated Google profile picture
    token_a_updated = make_test_jwt(
        user_a,
        "alice@example.com",
        full_name="Alice Updated",
        avatar_url="https://lh3.googleusercontent.com/alice-new.png",
    )
    returning = client.post(
        "/api/v1/auth/sync", headers={"Authorization": f"Bearer {token_a_updated}"}
    )
    assert returning.status_code == 200
    payload = returning.json()

    assert payload["first_login_created"] is False
    assert payload["wallets"]["video"]["balance"] == 10
    assert payload["wallets"]["image"]["balance"] == 5
    assert payload["wallets"]["video"]["next_reset_at"] == initial_reset_at
    assert payload["profile"]["full_name"] == "Alice Updated"
    assert payload["profile"]["avatar_url"] == "https://lh3.googleusercontent.com/alice-new.png"
    updated_login = datetime.fromisoformat(payload["profile"]["last_login_at"])
    assert updated_login > earlier_login


def test_user_a_cannot_impersonate_or_read_user_b_data(test_ctx) -> None:
    client, SessionLocal = test_ctx
    user_a = uuid.uuid4()
    user_b = uuid.uuid4()

    token_a = make_test_jwt(user_a, "usera@example.com", full_name="User A")
    token_b = make_test_jwt(user_b, "userb@example.com", full_name="User B")

    assert client.post("/api/v1/auth/sync", headers={"Authorization": f"Bearer {token_a}"}).status_code == 200
    assert client.post("/api/v1/auth/sync", headers={"Authorization": f"Bearer {token_b}"}).status_code == 200

    # Reduce User B's credits so User A and User B states are distinct
    with SessionLocal() as db:
        b_video = db.scalar(
            select(CreditWallet).where(
                CreditWallet.user_id == user_b, CreditWallet.wallet_type == "video"
            )
        )
        assert b_video is not None
        b_video.balance = 3
        db.commit()

    # User A attempts to spoof User B via body or query param
    spoof_sync = client.post(
        f"/api/v1/auth/sync?user_id={user_b}",
        headers={"Authorization": f"Bearer {token_a}"},
        json={"user_id": str(user_b), "id": str(user_b)},
    )
    assert spoof_sync.status_code == 200
    assert spoof_sync.json()["profile"]["id"] == str(user_a)
    assert spoof_sync.json()["wallets"]["video"]["balance"] == 20

    # User A /me only returns User A's data
    me_a = client.get(
        f"/api/v1/auth/me?user_id={user_b}",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert me_a.status_code == 200
    assert me_a.json()["profile"]["id"] == str(user_a)
    assert me_a.json()["profile"]["email"] == "usera@example.com"
    assert me_a.json()["wallets"]["video"]["balance"] == 20

    # User B remains intact and private
    me_b = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token_b}"})
    assert me_b.status_code == 200
    assert me_b.json()["profile"]["id"] == str(user_b)
    assert me_b.json()["wallets"]["video"]["balance"] == 3


def test_admin_role_enforced_from_database(test_ctx) -> None:
    client, SessionLocal = test_ctx
    user_a = uuid.uuid4()
    token_a = make_test_jwt(user_a, "usera@example.com")

    client.post("/api/v1/auth/sync", headers={"Authorization": f"Bearer {token_a}"})

    # Normal user denied
    denied = client.get(
        "/api/v1/_test/admin-only", headers={"Authorization": f"Bearer {token_a}"}
    )
    assert denied.status_code == 403

    # Grant admin role in DB
    with SessionLocal() as db:
        db.add(UserRole(user_id=user_a, role="admin"))
        db.commit()

    allowed = client.get(
        "/api/v1/_test/admin-only", headers={"Authorization": f"Bearer {token_a}"}
    )
    assert allowed.status_code == 200
    assert allowed.json() == {"ok": True}


def test_jwks_connection_error_surfaces_503(monkeypatch) -> None:
    import httpx
    from app.core.security import _get_jwks_client, decode_supabase_jwt
    from fastapi import HTTPException

    _get_jwks_client.cache_clear()
    es_like_token = (
        jwt.encode(
            {"sub": str(uuid.uuid4()), "aud": "authenticated", "email": "es@example.com"},
            TEST_JWT_SECRET,
            algorithm="HS256",
        )
    )
    # Build an unverified ES256 header token to exercise the ES256 JWKS lookup path cleanly
    import base64, json
    hdr = base64.urlsafe_b64encode(json.dumps({"alg": "ES256", "kid": "test-kid"}).encode()).rstrip(b"=").decode()
    fake_es_token = f"{hdr}.{es_like_token.split('.')[1]}.sig"

    def fail_get(*_args, **_kwargs):
        raise httpx.ConnectError("Simulated network block")

    monkeypatch.setattr(httpx.Client, "get", fail_get)
    settings = Settings(
        _env_file=None,
        SUPABASE_URL="https://unreachable.supabase.co",
        SUPABASE_PUBLISHABLE_KEY="sb_pub_test",
    )
    with pytest.raises(HTTPException) as exc_info:
        decode_supabase_jwt(fake_es_token, settings)
    assert exc_info.value.status_code == 503
    _get_jwks_client.cache_clear()
