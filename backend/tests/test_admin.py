from datetime import datetime, timedelta, timezone
import uuid

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.models import CreditLedger, GenerationJob, MediaAsset, Profile, UserRole
from app.db.session import get_db
from app.main import create_app
from app.providers.base import (
    ImageCapabilities,
    ImageProvider,
    VideoCapabilities,
    VideoProvider,
)
from app.services.credit_service import seed_default_settings
from app.services.generation_service import (
    get_image_provider,
    get_session_factory,
    get_storage_service,
    get_video_provider,
)
from app.services.storage_service import StorageService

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


class StubImageProvider(ImageProvider):
    @property
    def provider_name(self) -> str:
        return "cloudflare"

    @property
    def model_id(self) -> str:
        return "@cf/black-forest-labs/flux-1-schnell"

    def is_configured(self) -> bool:
        return True

    def capabilities(self) -> ImageCapabilities:
        return ImageCapabilities(
            provider_name=self.provider_name,
            model_id=self.model_id,
            supported_aspect_ratios=("1:1",),
            supported_qualities=("standard", "high_quality"),
            supports_negative_prompt=False,
            max_prompt_length=1500,
        )

    def run_text_chat(self, messages, *, max_tokens=350, temperature=0.0) -> str:
        raise AssertionError("AI provider must not be called in admin tests")

    def run_moderation_check(self, prompt_text: str) -> str:
        raise AssertionError("AI moderation must not be called in admin tests")

    def generate_image(self, request):
        raise AssertionError("AI generation must not be called in admin tests")


class StubVideoProvider(VideoProvider):
    @property
    def provider_name(self) -> str:
        return "huggingface_zerogpu"

    @property
    def model_id(self) -> str:
        return "Upsampler/wan-2-2-14b-text-to-video"

    def is_configured(self) -> bool:
        return True

    def capabilities(self) -> VideoCapabilities:
        return VideoCapabilities(
            provider_name=self.provider_name,
            model_id=self.model_id,
            supported_durations=(4,),
            supported_resolutions=("480p",),
            supported_aspect_ratios=("16:9", "9:16", "1:1"),
            supports_image_to_video=False,
            supports_negative_prompt=True,
            max_prompt_length=1500,
            estimated_gpu_seconds=40,
        )

    def generate_video(self, request):
        raise AssertionError("Video AI provider must not be called in admin tests")


class StubStorageService(StorageService):
    @property
    def bucket_name(self) -> str:
        return "novavideo-private"

    def is_configured(self) -> bool:
        return True

    def upload_bytes(self, object_path: str, content: bytes, content_type: str) -> str:
        return object_path

    def create_signed_url(self, object_path: str, *, expires_in: int = 3600, download_filename=None):
        return f"{TEST_SUPABASE_URL}/sign/{object_path}", datetime.now(timezone.utc)

    def delete_object(self, object_path: str) -> None:
        return None


@pytest.fixture()
def admin_ctx(tmp_path):
    db_file = tmp_path / "test_admin.db"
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
        SUPABASE_SECRET_KEY="sb_secret_test",
        SUPABASE_JWT_SECRET=TEST_JWT_SECRET,
        DATABASE_URL=f"sqlite:///{db_file}",
    )

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_session_factory] = lambda: TestingSessionLocal
    app.dependency_overrides[get_image_provider] = lambda: StubImageProvider()
    app.dependency_overrides[get_video_provider] = lambda: StubVideoProvider()
    app.dependency_overrides[get_storage_service] = lambda: StubStorageService()

    client = TestClient(app)
    return client, TestingSessionLocal


def _sync_user(client: TestClient, email: str) -> tuple[uuid.UUID, str]:
    uid = uuid.uuid4()
    token = make_test_jwt(uid, email)
    resp = client.post("/api/v1/auth/sync", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    return uid, token


def test_normal_user_receives_403_on_every_admin_api(admin_ctx) -> None:
    client, _ = admin_ctx
    target_uid, normal_token = _sync_user(client, "normal@example.com")
    fake_job_id = uuid.uuid4()

    requests = [
        ("GET", "/api/v1/admin/overview", None),
        ("GET", "/api/v1/admin/users", None),
        ("GET", "/api/v1/admin/jobs", None),
        (
            "POST",
            f"/api/v1/admin/users/{target_uid}/credits",
            {"wallet_type": "video", "amount_delta": 10, "reason": "Unauthorized grant"},
        ),
        ("POST", f"/api/v1/admin/jobs/{fake_job_id}/refund", None),
        ("GET", "/api/v1/admin/settings", None),
        ("PATCH", "/api/v1/admin/pricing/image_standard", {"credit_cost": 1}),
        ("PATCH", "/api/v1/admin/limits", {"daily_video_generation_limit": 99}),
    ]

    # Unauthenticated must get 401
    for method, url, body in requests:
        unauth_res = client.request(method, url, json=body)
        assert unauth_res.status_code == 401, f"Expected 401 for unauth {method} {url}"

    # Authenticated non-admin must get 403 on EVERY admin endpoint
    headers = {"Authorization": f"Bearer {normal_token}"}
    for method, url, body in requests:
        forbidden_res = client.request(method, url, headers=headers, json=body)
        assert forbidden_res.status_code == 403, f"Expected 403 for {method} {url}"
        assert forbidden_res.json()["detail"] == "Admin access required."


def test_admin_overview_users_jobs_credit_ledger_and_settings(admin_ctx) -> None:
    client, SessionLocal = admin_ctx
    admin_uid, admin_token = _sync_user(client, "boss@example.com")
    user_uid, user_token = _sync_user(client, "creator@example.com")

    # Promote admin strictly in database (no public endpoint exists)
    with SessionLocal() as db:
        db.add(UserRole(user_id=admin_uid, role="admin"))
        now = datetime.now(timezone.utc)
        completed_job = GenerationJob(
            user_id=user_uid,
            job_type="text_to_image",
            status="completed",
            original_prompt="Neon owl",
            normalized_prompt="Neon owl",
            detected_language="en",
            provider_name="cloudflare",
            model_name="@cf/black-forest-labs/flux-1-schnell",
            settings_json={"quality": "standard"},
            credit_cost=5,
            duration_ms=2100,
            created_at=now,
            completed_at=now,
            updated_at=now,
        )
        failed_job = GenerationJob(
            user_id=user_uid,
            job_type="text_to_video",
            status="failed",
            original_prompt="Failed clip test",
            provider_name="huggingface_zerogpu",
            model_name="Upsampler/wan-2-2-14b-text-to-video",
            settings_json={"duration_seconds": 4, "resolution": "480p"},
            credit_cost=10,
            refunded=False,
            error_message="Space paused",
            created_at=now,
            updated_at=now,
        )
        active_job = GenerationJob(
            user_id=user_uid,
            job_type="text_to_video",
            status="generating",
            original_prompt="Active render",
            provider_name="huggingface_zerogpu",
            model_name="Upsampler/wan-2-2-14b-text-to-video",
            settings_json={"duration_seconds": 4, "resolution": "480p"},
            credit_cost=10,
            created_at=now,
            updated_at=now,
        )
        db.add_all([completed_job, failed_job, active_job])
        db.flush()

        db.add(
            MediaAsset(
                user_id=user_uid,
                job_id=completed_job.id,
                media_type="image",
                storage_bucket="novavideo-private",
                storage_path=f"{user_uid}/images/owl.png",
                mime_type="image/png",
                file_size_bytes=4096,
                prompt_snapshot="Neon owl",
                settings_snapshot={},
                created_at=now,
                updated_at=now,
            )
        )
        profile = db.scalar(select(Profile).where(Profile.id == user_uid))
        assert profile is not None
        profile.storage_used_bytes = 4096
        db.commit()
        failed_job_id = failed_job.id

    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    user_headers = {"Authorization": f"Bearer {user_token}"}

    # 1. Overview telemetry matches DB truth
    ov_res = client.get("/api/v1/admin/overview", headers=admin_headers)
    assert ov_res.status_code == 200
    ov = ov_res.json()
    assert ov["total_users"] == 2
    assert ov["total_generations"] == 3
    assert ov["completed_jobs"] == 1
    assert ov["failed_jobs"] == 1
    assert ov["active_jobs"] == 1
    assert ov["total_media_assets"] == 1
    assert ov["total_images"] == 1
    assert ov["total_videos"] == 0
    assert ov["total_storage_used_bytes"] == 4096
    assert ov["daily_video_limit"] == 15
    assert ov["daily_image_limit"] == 100
    assert len(ov["providers"]) == 3

    # 2. Users list & search
    users_res = client.get("/api/v1/admin/users?q=creator", headers=admin_headers)
    assert users_res.status_code == 200
    assert users_res.json()["total"] == 1
    creator_row = users_res.json()["items"][0]
    assert creator_row["email"] == "creator@example.com"
    assert creator_row["total_jobs"] == 3
    assert creator_row["storage_used_bytes"] == 4096

    # 3. Job filtering
    failed_list = client.get("/api/v1/admin/jobs?status=failed", headers=admin_headers)
    assert failed_list.status_code == 200
    assert failed_list.json()["total"] == 1
    assert failed_list.json()["items"][0]["id"] == str(failed_job_id)

    # 4. Admin credit adjustment adds ledger entry and rejects negative balance
    bad_deduct = client.post(
        f"/api/v1/admin/users/{user_uid}/credits",
        headers=admin_headers,
        json={"wallet_type": "image", "amount_delta": -999, "reason": "Too large"},
    )
    assert bad_deduct.status_code == 400

    grant_res = client.post(
        f"/api/v1/admin/users/{user_uid}/credits",
        headers=admin_headers,
        json={"wallet_type": "video", "amount_delta": 15, "reason": "Support bonus credits"},
    )
    assert grant_res.status_code == 200
    assert grant_res.json()["balance_after"] == 35
    assert grant_res.json()["ledger_entry"]["entry_type"] == "admin_adjustment"
    assert grant_res.json()["ledger_entry"]["amount_delta"] == 15

    # Verify credit_ledger row exists with admin metadata and is visible in user's history
    hist_res = client.get(
        "/api/v1/credits/history?entry_type=admin_adjustment",
        headers=user_headers,
    )
    assert hist_res.status_code == 200
    assert hist_res.json()["total"] == 1
    assert "Support bonus credits" in hist_res.json()["items"][0]["description"]

    with SessionLocal() as db:
        adj_row = db.scalar(
            select(CreditLedger).where(
                CreditLedger.user_id == user_uid,
                CreditLedger.entry_type == "admin_adjustment",
            )
        )
        assert adj_row is not None
        assert adj_row.metadata_json is not None
        assert adj_row.metadata_json["adjusted_by_email"] == "boss@example.com"

    # 5. Pricing & daily limit updates reflect immediately
    settings_res = client.get("/api/v1/admin/settings", headers=admin_headers)
    assert settings_res.status_code == 200
    assert settings_res.json()["limits"]["daily_video_generation_limit"] == 15

    upd_price = client.patch(
        "/api/v1/admin/pricing/image_standard",
        headers=admin_headers,
        json={"credit_cost": 7},
    )
    assert upd_price.status_code == 200

    upd_limits = client.patch(
        "/api/v1/admin/limits",
        headers=admin_headers,
        json={"daily_video_generation_limit": 12, "daily_image_generation_limit": 150},
    )
    assert upd_limits.status_code == 200
    assert upd_limits.json()["limits"]["daily_video_generation_limit"] == 12
    assert upd_limits.json()["limits"]["daily_image_generation_limit"] == 150

    quote_after = client.post(
        "/api/v1/generations/quote",
        headers=user_headers,
        json={"media_type": "image", "quality": "standard"},
    )
    assert quote_after.status_code == 200
    assert quote_after.json()["credit_cost"] == 7

    bal_after = client.get("/api/v1/credits/balance", headers=user_headers)
    assert bal_after.status_code == 200
    assert bal_after.json()["app_daily_usage"]["video_limit"] == 12
    assert bal_after.json()["app_daily_usage"]["image_limit"] == 150

    # 6. Admin manual refund marks job refunded once and never twice
    refund_one = client.post(
        f"/api/v1/admin/jobs/{failed_job_id}/refund", headers=admin_headers
    )
    assert refund_one.status_code == 200
    assert refund_one.json()["refund_applied"] is True
    assert refund_one.json()["user_balance_after"] == 45  # 35 + 10

    refund_two = client.post(
        f"/api/v1/admin/jobs/{failed_job_id}/refund", headers=admin_headers
    )
    assert refund_two.status_code == 200
    assert refund_two.json()["refund_applied"] is False
    assert refund_two.json()["user_balance_after"] == 45
