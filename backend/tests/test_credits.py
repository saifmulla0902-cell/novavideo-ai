from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import threading
import uuid

import jwt
import pytest
from fastapi import Depends, Header
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.security import AuthenticatedUser, get_current_user
from app.db.base import Base
from app.db.models import CreditLedger, CreditWallet, GenerationJob, SystemSetting
from app.db.session import get_db
from app.main import create_app
from app.schemas.credits import QuoteRequest
from app.services.credit_service import (
    INSUFFICIENT_CREDITS_MESSAGE,
    QUOTA_EXCEEDED_MESSAGE,
    get_credit_balances,
    refund_failed_job,
    reserve_generation_credits,
    seed_default_settings,
)

TEST_JWT_SECRET = "test-super-secret-hs256-key-with-at-least-32-bytes"
TEST_SUPABASE_URL = "https://exampleproject.supabase.co"


def make_test_jwt(user_id: uuid.UUID, email: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "aud": "authenticated",
        "iss": f"{TEST_SUPABASE_URL}/auth/v1",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=2)).timestamp()),
        "email": email,
        "app_metadata": {"provider": "google"},
        "user_metadata": {"full_name": email.split("@")[0]},
    }
    return jwt.encode(payload, TEST_JWT_SECRET, algorithm="HS256")


class ReservePayload(BaseModel):
    quote: QuoteRequest
    prompt: str = "Test prompt in isolated test database"


@pytest.fixture()
def credit_ctx(tmp_path):
    db_file = tmp_path / "test_credits.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )

    @event.listens_for(engine, "connect")
    def _configure_sqlite(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )

    with TestingSessionLocal() as db:
        seed_default_settings(db)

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
        DATABASE_URL=f"sqlite:///{db_file}",
    )

    app = create_app()
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: test_settings

    # Test-only isolated endpoints exercising atomic credit reservation & refund without calling AI providers
    @app.post("/api/v1/_test/reserve")
    def _test_reserve(
        body: ReservePayload,
        idempotency_key: str = Header(..., alias="Idempotency-Key"),
        current_user: AuthenticatedUser = Depends(get_current_user),
        db: Session = Depends(get_db),
    ):
        job, balance, replayed = reserve_generation_credits(
            db,
            user_id=current_user.user_id,
            quote_req=body.quote,
            original_prompt=body.prompt,
            idempotency_key=idempotency_key,
        )
        return {
            "job_id": str(job.id),
            "credit_cost": job.credit_cost,
            "balance": balance,
            "replayed": replayed,
        }

    @app.post("/api/v1/_test/fail/{job_id}")
    def _test_fail_job(
        job_id: uuid.UUID,
        current_user: AuthenticatedUser = Depends(get_current_user),
        db: Session = Depends(get_db),
    ):
        job, balance, refund_applied = refund_failed_job(
            db,
            job_id=job_id,
            user_id=current_user.user_id,
            error_message="Simulated test job failure",
        )
        return {
            "job_id": str(job.id),
            "status": job.status,
            "refunded": job.refunded,
            "balance": balance,
            "refund_applied": refund_applied,
        }

    yield app, TestingSessionLocal

    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _sync_user(client: TestClient, user_id: uuid.UUID, email: str) -> str:
    token = make_test_jwt(user_id, email)
    res = client.post("/api/v1/auth/sync", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    return token


def test_pricing_quote_balance_and_history_endpoints(credit_ctx) -> None:
    app, _ = credit_ctx
    client = TestClient(app)

    # Protected endpoints reject unauthenticated callers
    assert client.get("/api/v1/credits/balance").status_code == 401
    assert client.get("/api/v1/credits/history").status_code == 401
    assert client.post(
        "/api/v1/generations/quote",
        json={"media_type": "image", "quality": "standard"},
    ).status_code == 401

    # Pricing matches Section 3
    pricing_res = client.get("/api/v1/credits/pricing")
    assert pricing_res.status_code == 200
    pricing = pricing_res.json()
    video_map = {item["setting_key"]: item["credit_cost"] for item in pricing["video"]}
    image_map = {item["setting_key"]: item["credit_cost"] for item in pricing["image"]}
    assert video_map == {
        "video_3s_480p": 8,
        "video_4s_480p": 10,
        "video_4s_720p": 20,
        "video_2s_512p_audio": 8,
        "video_2s_720p_audio": 12,
        "video_2s_1024p_upscaled_audio": 14,
        "video_3s_512p_audio": 12,
        "video_3s_720p_audio": 16,
        "video_3s_1024p_upscaled_audio": 18,
        "video_4s_512p_audio": 15,
        "video_4s_720p_audio": 20,
        "video_4s_1024p_upscaled_audio": 20,
        "video_6s_480p": 15,
        "video_6s_720p": 30,
        "video_8s_480p": 20,
        "video_8s_720p": 40,
    }
    assert image_map == {
        "image_standard": 5,
        "image_high_quality": 10,
        "image_standard_editing": 5,
    }

    user_a = uuid.uuid4()
    token_a = _sync_user(client, user_a, "alice@example.com")

    bal_res = client.get("/api/v1/credits/balance", headers={"Authorization": f"Bearer {token_a}"})
    assert bal_res.status_code == 200
    bal = bal_res.json()
    assert bal["video"]["balance"] == 20
    assert bal["image"]["balance"] == 20

    # Quote affordable option
    q1 = client.post(
        "/api/v1/generations/quote",
        headers={"Authorization": f"Bearer {token_a}"},
        json={"media_type": "video", "duration_seconds": 4, "resolution": "480p"},
    )
    assert q1.status_code == 200
    assert q1.json()["credit_cost"] == 10
    assert q1.json()["can_afford"] is True
    assert q1.json()["balance_after"] == 10

    # Quote unaffordable option (8s 720p = 40 > 20)
    q2 = client.post(
        "/api/v1/generations/quote",
        headers={"Authorization": f"Bearer {token_a}"},
        json={"media_type": "video", "duration_seconds": 8, "resolution": "720p"},
    )
    assert q2.status_code == 200
    assert q2.json()["credit_cost"] == 40
    assert q2.json()["can_afford"] is False
    assert q2.json()["reason"] == INSUFFICIENT_CREDITS_MESSAGE

    # History contains 2 signup_grant entries scoped to User A
    hist = client.get("/api/v1/credits/history", headers={"Authorization": f"Bearer {token_a}"})
    assert hist.status_code == 200
    assert hist.json()["total"] == 2
    assert {row["wallet_type"] for row in hist.json()["items"]} == {"video", "image"}

    # User B cannot see User A's history
    user_b = uuid.uuid4()
    token_b = _sync_user(client, user_b, "bob@example.com")
    hist_b = client.get(
        f"/api/v1/credits/history?user_id={user_a}",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert hist_b.status_code == 200
    assert hist_b.json()["total"] == 2
    assert all(
        "20" in item["description"] for item in hist_b.json()["items"]
    )


def test_double_click_on_generate_is_idempotent(credit_ctx) -> None:
    app, SessionLocal = credit_ctx
    with TestClient(app) as setup_client:
        user_a = uuid.uuid4()
        token_a = _sync_user(setup_client, user_a, "doubleclick@example.com")

    barrier = threading.Barrier(2)

    def send_click():
        with TestClient(app) as local_client:
            barrier.wait()
            return local_client.post(
                "/api/v1/_test/reserve",
                headers={
                    "Authorization": f"Bearer {token_a}",
                    "Idempotency-Key": "generate-btn-click-001",
                },
                json={
                    "quote": {
                        "media_type": "video",
                        "duration_seconds": 4,
                        "resolution": "480p",
                    }
                },
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        r1, r2 = [f.result() for f in (pool.submit(send_click), pool.submit(send_click))]

    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r1.json()["job_id"] == r2.json()["job_id"]
    assert {r1.json()["replayed"], r2.json()["replayed"]} == {False, True}

    with SessionLocal() as db:
        wallet = db.scalar(
            select(CreditWallet).where(
                CreditWallet.user_id == user_a, CreditWallet.wallet_type == "video"
            )
        )
        assert wallet is not None and wallet.balance == 10
        jobs = list(db.scalars(select(GenerationJob).where(GenerationJob.user_id == user_a)))
        assert len(jobs) == 1
        reserves = list(
            db.scalars(
                select(CreditLedger).where(
                    CreditLedger.user_id == user_a, CreditLedger.entry_type == "reserve"
                )
            )
        )
        assert len(reserves) == 1


def test_two_parallel_requests_with_low_balance_allows_only_one(credit_ctx) -> None:
    app, SessionLocal = credit_ctx
    with TestClient(app) as setup_client:
        user_a = uuid.uuid4()
        token_a = _sync_user(setup_client, user_a, "lowbal@example.com")
        # Spend 10 first -> 10 video credits remaining
        first = setup_client.post(
            "/api/v1/_test/reserve",
            headers={
                "Authorization": f"Bearer {token_a}",
                "Idempotency-Key": "seed-spend-10",
            },
            json={
                "quote": {"media_type": "video", "duration_seconds": 4, "resolution": "480p"}
            },
        )
        assert first.status_code == 200
        assert first.json()["balance"] == 10

    barrier = threading.Barrier(2)

    def send_concurrent_request(key: str):
        with TestClient(app) as local_client:
            barrier.wait()
            return local_client.post(
                "/api/v1/_test/reserve",
                headers={
                    "Authorization": f"Bearer {token_a}",
                    "Idempotency-Key": key,
                },
                json={
                    "quote": {"media_type": "video", "duration_seconds": 4, "resolution": "480p"}
                },
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        res_a, res_b = [
            f.result()
            for f in (
                pool.submit(send_concurrent_request, "parallel-key-1"),
                pool.submit(send_concurrent_request, "parallel-key-2"),
            )
        ]

    statuses = sorted([res_a.status_code, res_b.status_code])
    assert statuses == [200, 400]
    failed_res = res_a if res_a.status_code == 400 else res_b
    assert failed_res.json()["detail"] == INSUFFICIENT_CREDITS_MESSAGE

    with SessionLocal() as db:
        wallet = db.scalar(
            select(CreditWallet).where(
                CreditWallet.user_id == user_a, CreditWallet.wallet_type == "video"
            )
        )
        assert wallet is not None and wallet.balance == 0
        jobs = list(db.scalars(select(GenerationJob).where(GenerationJob.user_id == user_a)))
        assert len(jobs) == 2  # 1 initial + 1 of the 2 parallel requests


def test_exact_refund_never_duplicated_even_in_parallel(credit_ctx) -> None:
    app, SessionLocal = credit_ctx
    with TestClient(app) as client:
        user_a = uuid.uuid4()
        token_a = _sync_user(client, user_a, "refund@example.com")

        res = client.post(
            "/api/v1/_test/reserve",
            headers={
                "Authorization": f"Bearer {token_a}",
                "Idempotency-Key": "job-to-fail-1",
            },
            json={
                "quote": {"media_type": "video", "duration_seconds": 6, "resolution": "480p"}
            },
        )
        assert res.status_code == 200
        assert res.json()["credit_cost"] == 15
        assert res.json()["balance"] == 5
        job_id = res.json()["job_id"]

    barrier = threading.Barrier(2)

    def trigger_refund():
        with TestClient(app) as local_client:
            barrier.wait()
            return local_client.post(
                f"/api/v1/_test/fail/{job_id}",
                headers={"Authorization": f"Bearer {token_a}"},
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1, f2 = [f.result() for f in (pool.submit(trigger_refund), pool.submit(trigger_refund))]

    assert f1.status_code == 200 and f2.status_code == 200
    assert {f1.json()["refund_applied"], f2.json()["refund_applied"]} == {True, False}

    # Sequential third call also does nothing
    with TestClient(app) as client:
        f3 = client.post(
            f"/api/v1/_test/fail/{job_id}",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert f3.status_code == 200
        assert f3.json()["refund_applied"] is False
        assert f3.json()["balance"] == 20

    with SessionLocal() as db:
        refunds = list(
            db.scalars(
                select(CreditLedger).where(
                    CreditLedger.user_id == user_a, CreditLedger.entry_type == "refund"
                )
            )
        )
        assert len(refunds) == 1
        assert refunds[0].amount_delta == 15
        assert refunds[0].balance_after == 20


def test_individual_24h_reset_behavior(credit_ctx) -> None:
    app, SessionLocal = credit_ctx
    with TestClient(app) as client:
        user_a = uuid.uuid4()
        token_a = _sync_user(client, user_a, "reset24@example.com")

        spend = client.post(
            "/api/v1/_test/reserve",
            headers={
                "Authorization": f"Bearer {token_a}",
                "Idempotency-Key": "spend-before-reset",
            },
            json={"quote": {"media_type": "image", "quality": "high_quality"}},
        )
        assert spend.status_code == 200
        assert spend.json()["balance"] == 10

    with SessionLocal() as db:
        image_wallet = db.scalar(
            select(CreditWallet).where(
                CreditWallet.user_id == user_a, CreditWallet.wallet_type == "image"
            )
        )
        assert image_wallet is not None
        anchor_reset = image_wallet.next_reset_at
        if anchor_reset.tzinfo is None:
            anchor_reset = anchor_reset.replace(tzinfo=timezone.utc)

        # 23 hours later: NO reset yet
        before_24h = anchor_reset - timedelta(hours=1)
        bal_early = get_credit_balances(db, user_a, now=before_24h)
        assert bal_early.image.balance == 10

        # 24h05m later: resets back to 20 and advances next_reset_at by 24h from anchor
        after_24h = anchor_reset + timedelta(minutes=5)
        bal_reset = get_credit_balances(db, user_a, now=after_24h)
        assert bal_reset.image.balance == 20
        assert bal_reset.image.next_reset_at == anchor_reset + timedelta(hours=24)

        # Ledger recorded exactly one daily_reset per wallet
        resets = list(
            db.scalars(
                select(CreditLedger).where(
                    CreditLedger.user_id == user_a, CreditLedger.entry_type == "daily_reset"
                )
            )
        )
        assert len(resets) == 2  # video + image wallets


def test_app_wide_daily_limit_enforced_with_exact_message(credit_ctx) -> None:
    app, SessionLocal = credit_ctx

    # Lower daily_video_generation_limit to 2 in system_settings
    with SessionLocal() as db:
        row = db.scalar(
            select(SystemSetting).where(
                SystemSetting.setting_key == "daily_video_generation_limit"
            )
        )
        assert row is not None
        row.value_json = {"limit": 2}
        db.commit()

    with TestClient(app) as client:
        user_a = uuid.uuid4()
        user_b = uuid.uuid4()
        user_c = uuid.uuid4()
        tok_a = _sync_user(client, user_a, "ua@example.com")
        tok_b = _sync_user(client, user_b, "ub@example.com")
        tok_c = _sync_user(client, user_c, "uc@example.com")

        r_a = client.post(
            "/api/v1/_test/reserve",
            headers={"Authorization": f"Bearer {tok_a}", "Idempotency-Key": "limit-a"},
            json={"quote": {"media_type": "video", "duration_seconds": 4, "resolution": "480p"}},
        )
        assert r_a.status_code == 200

        r_b = client.post(
            "/api/v1/_test/reserve",
            headers={"Authorization": f"Bearer {tok_b}", "Idempotency-Key": "limit-b"},
            json={"quote": {"media_type": "video", "duration_seconds": 4, "resolution": "480p"}},
        )
        assert r_b.status_code == 200

        # Quote for User C shows quota exhausted
        quote_c = client.post(
            "/api/v1/generations/quote",
            headers={"Authorization": f"Bearer {tok_c}"},
            json={"media_type": "video", "duration_seconds": 4, "resolution": "480p"},
        )
        assert quote_c.status_code == 200
        assert quote_c.json()["quota_available"] is False
        assert quote_c.json()["reason"] == QUOTA_EXCEEDED_MESSAGE

        # Reserve for User C is blocked with 429 and exact message, without deducting credits
        r_c = client.post(
            "/api/v1/_test/reserve",
            headers={"Authorization": f"Bearer {tok_c}", "Idempotency-Key": "limit-c"},
            json={"quote": {"media_type": "video", "duration_seconds": 4, "resolution": "480p"}},
        )
        assert r_c.status_code == 429
        assert r_c.json()["detail"] == QUOTA_EXCEEDED_MESSAGE

        bal_c = client.get("/api/v1/credits/balance", headers={"Authorization": f"Bearer {tok_c}"})
        assert bal_c.status_code == 200
        assert bal_c.json()["video"]["balance"] == 20
        assert bal_c.json()["app_daily_usage"]["video_used"] == 2
        assert bal_c.json()["app_daily_usage"]["video_limit"] == 2
