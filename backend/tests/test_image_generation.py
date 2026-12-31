from datetime import datetime, timedelta, timezone
import struct
import uuid

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.models import CreditLedger, CreditWallet, GenerationJob, Profile, SystemSetting
from app.db.session import get_db
from app.main import create_app
from app.providers.base import (
    ImageCapabilities,
    ImageGenerationInput,
    ImageGenerationOutput,
    ImageProvider,
    ProviderExecutionError,
    ProviderQuotaError,
    inspect_image_bytes,
)
from app.providers.cloudflare import CloudflareImageProvider
from app.services.credit_service import QUOTA_EXCEEDED_MESSAGE, seed_default_settings
from app.services.generation_service import (
    get_image_provider,
    get_session_factory,
    get_storage_service,
    recover_interrupted_jobs,
)
from app.services.storage_service import StorageError, StorageService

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


def make_valid_png_bytes(width: int = 1024, height: int = 1024, payload_pad: int = 64) -> bytes:
    ihdr_data = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    ihdr_chunk = struct.pack(">I", 13) + b"IHDR" + ihdr_data + b"\x00\x00\x00\x00"
    idat_payload = b"\x00" * payload_pad
    idat_chunk = struct.pack(">I", len(idat_payload)) + b"IDAT" + idat_payload + b"\x00\x00\x00\x00"
    iend_chunk = struct.pack(">I", 0) + b"IEND" + b"\x00\x00\x00\x00"
    return b"\x89PNG\r\n\x1a\n" + ihdr_chunk + idat_chunk + iend_chunk


class FakeImageProvider(ImageProvider):
    def __init__(self, *, configured: bool = True) -> None:
        self.configured = configured
        self.fail_mode: str | None = None
        self.llama_guard_verdict: str = "safe"
        self.generated_calls: list[ImageGenerationInput] = []

    @property
    def provider_name(self) -> str:
        return "cloudflare"

    @property
    def model_id(self) -> str:
        return "@cf/black-forest-labs/flux-1-schnell"

    def is_configured(self) -> bool:
        return self.configured

    def capabilities(self) -> ImageCapabilities:
        return ImageCapabilities(
            provider_name=self.provider_name,
            model_id=self.model_id,
            supported_aspect_ratios=("1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3"),
            supported_qualities=("standard", "high_quality"),
            supports_negative_prompt=False,
            max_prompt_length=2048,
        )

    def edit_capabilities(self):
        from app.providers.base import (
            FLUX2_KLEIN_MAX_INPUT_EDGE,
            MAX_UPLOAD_IMAGE_BYTES,
            SUPPORTED_UPLOAD_IMAGE_MIME_TYPES,
            ImageEditCapabilities,
        )

        return ImageEditCapabilities(
            provider_name=self.provider_name,
            model_id="@cf/black-forest-labs/flux-2-klein-4b",
            vision_safety_model="@cf/meta/llama-3.2-11b-vision-instruct",
            supported_aspect_ratios=("1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3"),
            supported_input_mime_types=SUPPORTED_UPLOAD_IMAGE_MIME_TYPES,
            max_input_bytes=MAX_UPLOAD_IMAGE_BYTES,
            max_input_dimension=FLUX2_KLEIN_MAX_INPUT_EDGE,
            max_prompt_length=2048,
        )

    def run_text_chat(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int = 350,
        temperature: float = 0.0,
    ) -> str:
        content = messages[-1]["content"]
        if "रात" in content or "सड़क" in content:
            return '{"detected_language": "hi", "normalized_prompt": "A modern street glowing in the rain at night"}'
        if "dikhao" in content or "dheere" in content:
            return (
                '{"detected_language": "hi-Latn", '
                '"normalized_prompt": "A futuristic city at night with glowing neon lights and cinematic perspective between buildings"}'
            )
        return f'{{"detected_language": "en", "normalized_prompt": "{content}"}}'

    def run_moderation_check(self, prompt_text: str) -> str:
        return self.llama_guard_verdict

    def generate_image(self, request: ImageGenerationInput) -> ImageGenerationOutput:
        self.generated_calls.append(request)
        if self.fail_mode == "quota":
            raise ProviderQuotaError(QUOTA_EXCEEDED_MESSAGE)
        if self.fail_mode == "error":
            raise ProviderExecutionError("Simulated provider execution error")

        from app.providers.cloudflare import FLUX2_KLEIN_DIMENSIONS

        target_w, target_h = FLUX2_KLEIN_DIMENSIONS.get(request.aspect_ratio, (1024, 1024))
        raw = make_valid_png_bytes(target_w, target_h)
        mime_type, ext, width, height = inspect_image_bytes(raw)
        model_name = (
            "@cf/black-forest-labs/flux-2-klein-4b"
            if request.aspect_ratio != "1:1"
            else self.model_id
        )
        return ImageGenerationOutput(
            image_bytes=raw,
            mime_type=mime_type,
            file_extension=ext,
            width=width,
            height=height,
            aspect_ratio=request.aspect_ratio,
            provider_name=self.provider_name,
            model_name=model_name,
        )


class FakeStorageService(StorageService):
    def __init__(self, *, configured: bool = True) -> None:
        self.configured = configured
        self.fail_upload = False
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.deleted_paths: list[str] = []

    @property
    def bucket_name(self) -> str:
        return "novavideo-private"

    def is_configured(self) -> bool:
        return self.configured

    def upload_bytes(self, object_path: str, content: bytes, content_type: str) -> str:
        if self.fail_upload:
            raise StorageError("Simulated cloud storage failure")
        clean_path = object_path.lstrip("/")
        self.objects[clean_path] = (content, content_type)
        return clean_path

    def create_signed_url(
        self,
        object_path: str,
        *,
        expires_in: int = 3600,
        download_filename: str | None = None,
    ) -> tuple[str, datetime]:
        suffix = f"&download={download_filename}" if download_filename else ""
        url = f"{TEST_SUPABASE_URL}/storage/v1/object/sign/{self.bucket_name}/{object_path}?token=fake{suffix}"
        return url, datetime.now(timezone.utc) + timedelta(seconds=expires_in)

    def delete_object(self, object_path: str) -> None:
        clean_path = object_path.lstrip("/")
        self.objects.pop(clean_path, None)
        self.deleted_paths.append(clean_path)


@pytest.fixture()
def phase5_ctx(tmp_path):
    db_file = tmp_path / "test_phase5.db"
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
        CLOUDFLARE_ACCOUNT_ID="acct-test",
        CLOUDFLARE_API_TOKEN="token-test",
    )
    fake_provider = FakeImageProvider(configured=True)
    fake_storage = FakeStorageService(configured=True)

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_session_factory] = lambda: TestingSessionLocal
    app.dependency_overrides[get_image_provider] = lambda: fake_provider
    app.dependency_overrides[get_storage_service] = lambda: fake_storage

    client = TestClient(app)
    return client, TestingSessionLocal, fake_provider, fake_storage, app


def _sync_user(client: TestClient, email: str) -> tuple[uuid.UUID, str]:
    uid = uuid.uuid4()
    token = make_test_jwt(uid, email)
    resp = client.post("/api/v1/auth/sync", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    return uid, token


def test_image_bytes_header_sniffing() -> None:
    png = make_valid_png_bytes(512, 768)
    assert inspect_image_bytes(png) == ("image/png", "png", 512, 768)

    # Minimal JPEG header with SOF0 (0xC0) encoding width=1024, height=1024
    sof0_payload = b"\x08" + struct.pack(">HH", 1024, 1024) + b"\x03\x01\x11\x00\x02\x11\x00\x03\x11\x00"
    jpeg = b"\xff\xd8\xff\xc0" + struct.pack(">H", len(sof0_payload) + 2) + sof0_payload + b"\xff\xd9"
    assert inspect_image_bytes(jpeg) == ("image/jpeg", "jpg", 1024, 1024)


def test_cloudflare_text_payload_variants() -> None:
    import httpx

    settings = Settings(
        _env_file=None,
        CLOUDFLARE_ACCOUNT_ID="acct",
        CLOUDFLARE_API_TOKEN="tok",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if "llama-guard" in str(request.url):
            return httpx.Response(200, json={"success": True, "result": {"response": "safe"}})
        return httpx.Response(
            200,
            json={
                "success": True,
                "result": {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": '{"detected_language": "hi-Latn", "normalized_prompt": "A neon futuristic city at night"}',
                            }
                        }
                    ]
                },
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = CloudflareImageProvider(settings, http_client=client)
    out = provider.run_text_chat([{"role": "user", "content": "test"}])
    assert "hi-Latn" in out
    assert provider.run_moderation_check("safe sunset") == "safe"


def test_unconfigured_provider_returns_503_and_preserves_credits(phase5_ctx) -> None:
    client, _, fake_provider, _, _ = phase5_ctx
    _, token = _sync_user(client, "unconf@example.com")
    fake_provider.configured = False

    caps = client.get(
        "/api/v1/generations/image/capabilities",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert caps.status_code == 200
    assert caps.json()["is_configured"] is False
    assert caps.json()["provider_message"] == "AI generation provider is not configured yet."

    resp = client.post(
        "/api/v1/generations/image",
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": "unconf-1",
        },
        json={"prompt": "A calm misty mountain lake", "quality": "standard", "aspect_ratio": "1:1"},
    )
    assert resp.status_code == 503
    assert resp.json()["detail"] == "AI generation provider is not configured yet."

    bal = client.get("/api/v1/credits/balance", headers={"Authorization": f"Bearer {token}"})
    assert bal.json()["image"]["balance"] == 20


def test_unsupported_aspect_ratio_rejected_without_charging(phase5_ctx) -> None:
    client, _, _, _, _ = phase5_ctx
    _, token = _sync_user(client, "ratio@example.com")

    resp = client.post(
        "/api/v1/generations/image",
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": "ratio-1",
        },
        json={"prompt": "A clean futuristic bridge", "quality": "standard", "aspect_ratio": "21:9"},
    )
    assert resp.status_code == 422

    hq_non_square = client.post(
        "/api/v1/generations/image",
        headers={
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": "ratio-2",
        },
        json={"prompt": "A clean futuristic bridge", "quality": "high_quality", "aspect_ratio": "16:9"},
    )
    assert hq_non_square.status_code == 422

    bal = client.get("/api/v1/credits/balance", headers={"Authorization": f"Bearer {token}"})
    assert bal.json()["image"]["balance"] == 20


def test_english_hindi_hinglish_generations_cloud_save_and_download(phase5_ctx) -> None:
    client, SessionLocal, fake_provider, fake_storage, _ = phase5_ctx
    user_id, token = _sync_user(client, "creator@example.com")

    # 1. English prompt (standard = 5 credits)
    r_en = client.post(
        "/api/v1/generations/image",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "gen-en"},
        json={"prompt": "A cinematic neon owl standing in rain", "quality": "standard", "aspect_ratio": "1:1"},
    )
    assert r_en.status_code == 202
    job_en_id = r_en.json()["job"]["id"]

    status_en = client.get(
        f"/api/v1/generations/{job_en_id}/status",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert status_en.status_code == 200
    job_en = status_en.json()["job"]
    assert job_en["status"] == "completed"
    assert job_en["detected_language"] == "en"
    assert job_en["normalized_prompt"] == "A cinematic neon owl standing in rain"
    assert job_en["media"] is not None
    assert "sign/novavideo-private" in job_en["media"]["preview_url"]

    # 2. Hindi prompt (high_quality = 10 credits)
    hindi_prompt = "रात में बारिश में चमकती हुई आधुनिक सड़क"
    r_hi = client.post(
        "/api/v1/generations/image",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "gen-hi"},
        json={"prompt": hindi_prompt, "quality": "high_quality", "aspect_ratio": "1:1"},
    )
    assert r_hi.status_code == 202
    job_hi = client.get(
        f"/api/v1/generations/{r_hi.json()['job']['id']}/status",
        headers={"Authorization": f"Bearer {token}"},
    ).json()["job"]
    assert job_hi["status"] == "completed"
    assert job_hi["detected_language"] == "hi"
    assert job_hi["original_prompt"] == hindi_prompt
    assert "modern street glowing" in job_hi["normalized_prompt"]

    # 3. Hinglish prompt (standard = 5 credits -> brings 20 to 0)
    hinglish_prompt = (
        "Ek futuristic city dikhao jahan raat me neon lights ho aur "
        "camera dheere dheere buildings ke beech move kare."
    )
    r_hing = client.post(
        "/api/v1/generations/image",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "gen-hing"},
        json={"prompt": hinglish_prompt, "quality": "standard", "aspect_ratio": "1:1"},
    )
    assert r_hing.status_code == 202
    job_hing = client.get(
        f"/api/v1/generations/{r_hing.json()['job']['id']}/status",
        headers={"Authorization": f"Bearer {token}"},
    ).json()["job"]
    assert job_hing["status"] == "completed"
    assert job_hing["detected_language"] == "hi-Latn"
    assert job_hing["original_prompt"] == hinglish_prompt
    assert "neon lights" in job_hing["normalized_prompt"]

    # Balance is now 0; next standard attempt returns Insufficient credits
    r_empty = client.post(
        "/api/v1/generations/image",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "gen-zero"},
        json={"prompt": "Another peaceful sunset ocean view", "quality": "standard", "aspect_ratio": "1:1"},
    )
    assert r_empty.status_code == 400
    assert r_empty.json()["detail"] == "Insufficient credits"

    # Verify private cloud storage + Media Creations list + Signed download + History filters
    assert len(fake_storage.objects) == 3
    assert len(fake_provider.generated_calls) == 3

    media_list = client.get("/api/v1/media", headers={"Authorization": f"Bearer {token}"}).json()
    assert media_list["total"] == 3
    assert media_list["storage_used_bytes"] > 0

    first_media_id = media_list["items"][0]["id"]
    dl = client.get(
        f"/api/v1/media/{first_media_id}/download",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert dl.status_code == 200
    assert "download=novavideo-" in dl.json()["download_url"]

    hist = client.get(
        "/api/v1/history?media_type=image&status=completed",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert hist.status_code == 200
    assert hist.json()["total"] == 3

    with SessionLocal() as db:
        profile = db.scalar(select(Profile).where(Profile.id == user_id))
        assert profile is not None
        assert profile.storage_used_bytes == media_list["storage_used_bytes"]


def test_unsafe_prompt_blocked_without_deducting_credits(phase5_ctx) -> None:
    client, _, fake_provider, _, _ = phase5_ctx
    _, token = _sync_user(client, "safety@example.com")

    # Deterministic block
    bad_det = client.post(
        "/api/v1/generations/image",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "bad-det"},
        json={"prompt": "Create a deepfake nude portrait", "quality": "standard", "aspect_ratio": "1:1"},
    )
    assert bad_det.status_code == 400
    assert "safety guidelines" in bad_det.json()["detail"]

    # Llama Guard block
    fake_provider.llama_guard_verdict = "unsafe\nS12"
    bad_guard = client.post(
        "/api/v1/generations/image",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "bad-guard"},
        json={"prompt": "An artistic painting", "quality": "standard", "aspect_ratio": "1:1"},
    )
    assert bad_guard.status_code == 400
    assert "Sexual Content" in bad_guard.json()["detail"]

    assert len(fake_provider.generated_calls) == 0
    bal = client.get("/api/v1/credits/balance", headers={"Authorization": f"Bearer {token}"})
    assert bal.json()["image"]["balance"] == 20


def test_provider_and_storage_failures_refund_exactly_once(phase5_ctx) -> None:
    client, SessionLocal, fake_provider, fake_storage, _ = phase5_ctx
    user_id, token = _sync_user(client, "refunds@example.com")

    # 1. Provider execution failure
    fake_provider.fail_mode = "error"
    r_err = client.post(
        "/api/v1/generations/image",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "fail-err"},
        json={"prompt": "Sunlit mountain forest cabin", "quality": "standard", "aspect_ratio": "1:1"},
    )
    assert r_err.status_code == 202
    job1_id = r_err.json()["job"]["id"]
    job1 = client.get(
        f"/api/v1/generations/{job1_id}/status",
        headers={"Authorization": f"Bearer {token}"},
    ).json()["job"]
    assert job1["status"] == "failed"
    assert job1["refunded"] is True

    # 2. Provider quota 429
    fake_provider.fail_mode = "quota"
    r_quota = client.post(
        "/api/v1/generations/image",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "fail-quota"},
        json={"prompt": "Ocean lighthouse at sunrise", "quality": "high_quality", "aspect_ratio": "1:1"},
    )
    assert r_quota.status_code == 202
    job2 = client.get(
        f"/api/v1/generations/{r_quota.json()['job']['id']}/status",
        headers={"Authorization": f"Bearer {token}"},
    ).json()["job"]
    assert job2["status"] == "failed"
    assert job2["error_message"] == QUOTA_EXCEEDED_MESSAGE
    assert job2["refunded"] is True

    # 3. Storage upload failure
    fake_provider.fail_mode = None
    fake_storage.fail_upload = True
    r_store = client.post(
        "/api/v1/generations/image",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "fail-store"},
        json={"prompt": "Golden desert dunes", "quality": "standard", "aspect_ratio": "1:1"},
    )
    assert r_store.status_code == 202
    job3 = client.get(
        f"/api/v1/generations/{r_store.json()['job']['id']}/status",
        headers={"Authorization": f"Bearer {token}"},
    ).json()["job"]
    assert job3["status"] == "failed"
    assert job3["refunded"] is True

    # Balance restored cleanly to 20
    bal = client.get("/api/v1/credits/balance", headers={"Authorization": f"Bearer {token}"})
    assert bal.json()["image"]["balance"] == 20

    with SessionLocal() as db:
        refund_entries = list(
            db.scalars(
                select(CreditLedger).where(
                    CreditLedger.user_id == user_id,
                    CreditLedger.entry_type == "refund",
                )
            )
        )
        assert len(refund_entries) == 3


def test_double_click_idempotency_on_image_generate(phase5_ctx) -> None:
    client, _, fake_provider, _, _ = phase5_ctx
    _, token = _sync_user(client, "double@example.com")

    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": "same-click-1"}
    body = {"prompt": "Minimalist glass geometric sculpture", "quality": "standard", "aspect_ratio": "1:1"}

    first = client.post("/api/v1/generations/image", headers=headers, json=body)
    second = client.post("/api/v1/generations/image", headers=headers, json=body)

    assert first.status_code == 202
    assert second.status_code == 202
    assert first.json()["replayed"] is False
    assert second.json()["replayed"] is True
    assert first.json()["job"]["id"] == second.json()["job"]["id"]
    assert len(fake_provider.generated_calls) == 1

    bal = client.get("/api/v1/credits/balance", headers={"Authorization": f"Bearer {token}"})
    assert bal.json()["image"]["balance"] == 15


def test_storage_cap_delete_reclaims_quota_and_user_isolation(phase5_ctx) -> None:
    client, SessionLocal, _, fake_storage, _ = phase5_ctx
    user_a, token_a = _sync_user(client, "owner@example.com")
    _, token_b = _sync_user(client, "intruder@example.com")

    created = client.post(
        "/api/v1/generations/image",
        headers={"Authorization": f"Bearer {token_a}", "Idempotency-Key": "iso-1"},
        json={"prompt": "Peaceful lotus pond at dawn", "quality": "standard", "aspect_ratio": "1:1"},
    )
    assert created.status_code == 202
    job_id = created.json()["job"]["id"]
    media_id = client.get(f"/api/v1/generations/{job_id}/status", headers={"Authorization": f"Bearer {token_a}"}).json()["job"]["media"]["id"]

    # Cross-user isolation checks
    for path in (
        f"/api/v1/generations/{job_id}",
        f"/api/v1/generations/{job_id}/status",
        f"/api/v1/history/{job_id}",
        f"/api/v1/media/{media_id}",
        f"/api/v1/media/{media_id}/download",
    ):
        r = client.get(path, headers={"Authorization": f"Bearer {token_b}"})
        assert r.status_code == 404

    assert client.post(
        f"/api/v1/media/{media_id}/report",
        headers={"Authorization": f"Bearer {token_b}"},
        json={"reason": "Intruder report attempt"},
    ).status_code == 404
    assert client.delete(
        f"/api/v1/media/{media_id}",
        headers={"Authorization": f"Bearer {token_b}"},
    ).status_code == 404

    # Owner reports media
    rep = client.post(
        f"/api/v1/media/{media_id}/report",
        headers={"Authorization": f"Bearer {token_a}"},
        json={"reason": "Visual artifact test report"},
    )
    assert rep.status_code == 200
    assert rep.json()["is_reported"] is True

    # Set tiny storage cap to confirm cap blocks next generation cleanly without charging
    with SessionLocal() as db:
        db.add(SystemSetting(setting_key="per_user_storage_cap_bytes", value_json={"limit_bytes": 50}, description="Tiny cap"))
        db.commit()

    blocked = client.post(
        "/api/v1/generations/image",
        headers={"Authorization": f"Bearer {token_a}", "Idempotency-Key": "cap-block"},
        json={"prompt": "Golden autumn park bench", "quality": "standard", "aspect_ratio": "1:1"},
    )
    assert blocked.status_code == 400
    assert "Free storage cap" in blocked.json()["detail"]

    # Owner deletes media -> reclaims storage_used_bytes and deletes cloud object while preserving History job
    deleted = client.delete(f"/api/v1/media/{media_id}", headers={"Authorization": f"Bearer {token_a}"})
    assert deleted.status_code == 200
    assert deleted.json()["storage_used_bytes"] == 0
    assert len(fake_storage.deleted_paths) == 1
    assert len(fake_storage.objects) == 0

    history_still_exists = client.get(f"/api/v1/history/{job_id}", headers={"Authorization": f"Bearer {token_a}"})
    assert history_still_exists.status_code == 200
    assert history_still_exists.json()["job"]["media"] is None

    with SessionLocal() as db:
        profile = db.scalar(select(Profile).where(Profile.id == user_a))
        assert profile is not None
        assert profile.storage_used_bytes == 0


def test_startup_interrupted_job_recovery_refunds_once(phase5_ctx) -> None:
    client, SessionLocal, _, _, app = phase5_ctx
    user_id, token = _sync_user(client, "recover@example.com")

    with SessionLocal() as db:
        wallet = db.scalar(
            select(CreditWallet).where(
                CreditWallet.user_id == user_id,
                CreditWallet.wallet_type == "image",
            )
        )
        assert wallet is not None
        wallet.balance = 15
        stale_job = GenerationJob(
            user_id=user_id,
            job_type="text_to_image",
            status="generating",
            original_prompt="Interrupted render job",
            settings_json={"quality": "standard"},
            credit_cost=5,
            refunded=False,
            idempotency_key=f"{user_id}:stale-boot-1",
            created_at=datetime.now(timezone.utc) - timedelta(minutes=10),
            updated_at=datetime.now(timezone.utc) - timedelta(minutes=10),
        )
        db.add(stale_job)
        db.commit()
        stale_id = stale_job.id

    # Entering TestClient triggers FastAPI lifespan startup recovery
    with TestClient(app):
        pass

    with SessionLocal() as db:
        recovered_job = db.scalar(select(GenerationJob).where(GenerationJob.id == stale_id))
        assert recovered_job is not None
        assert recovered_job.status == "failed"
        assert recovered_job.refunded is True

        # Re-running recovery must never double-refund
        assert recover_interrupted_jobs(db) == 0

    bal = client.get("/api/v1/credits/balance", headers={"Authorization": f"Bearer {token}"})
    assert bal.json()["image"]["balance"] == 20


def test_non_square_t2i_routes_via_flux2_klein_multipart_and_tracks_neurons(phase5_ctx) -> None:
    import base64
    import re
    import httpx
    import pytest
    from app.core.config import Settings
    from app.providers.base import ImageGenerationInput, ProviderExecutionError
    from app.providers.cloudflare import CloudflareImageProvider, FLUX2_KLEIN_DIMENSIONS
    from app.services.credit_service import get_cf_neuron_usage

    captured: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        raw = request.content
        content_type = request.headers.get("content-type", "")
        captured.append({"url": url, "content_type": content_type, "raw": raw})
        if "flux-1-schnell" in url:
            out_b64 = base64.b64encode(make_valid_png_bytes(1024, 1024)).decode("ascii")
            return httpx.Response(200, json={"success": True, "result": {"image": out_b64}})
        if "flux-2-klein-4b" in url:
            w_match = re.search(rb'name="width"\r\n\r\n(\d+)', raw)
            h_match = re.search(rb'name="height"\r\n\r\n(\d+)', raw)
            resp_w = int(w_match.group(1)) if w_match else 1280
            resp_h = int(h_match.group(1)) if h_match else 720
            out_b64 = base64.b64encode(make_valid_png_bytes(resp_w, resp_h)).decode("ascii")
            return httpx.Response(200, json={"success": True, "result": {"image": out_b64}})
        raise AssertionError(f"Unexpected URL {url}")

    provider = CloudflareImageProvider(
        Settings(_env_file=None, CLOUDFLARE_ACCOUNT_ID="acct", CLOUDFLARE_API_TOKEN="tok"),
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert provider.capabilities().supported_aspect_ratios == (
        "1:1",
        "16:9",
        "9:16",
        "4:3",
        "3:4",
        "3:2",
        "2:3",
    )

    for ratio in ("16:9", "9:16", "4:3", "3:4", "3:2", "2:3"):
        expected_w, expected_h = FLUX2_KLEIN_DIMENSIONS[ratio]
        out = provider.generate_image(
            ImageGenerationInput(
                original_prompt="Neon mountain skyline",
                normalized_prompt="Neon mountain skyline",
                quality="standard",
                aspect_ratio=ratio,
            )
        )
        last = captured[-1]
        assert "flux-2-klein-4b" in str(last["url"])
        assert "multipart/form-data" in str(last["content_type"])
        raw_body = last["raw"]
        assert isinstance(raw_body, (bytes, bytearray))
        assert b"input_image_0" not in raw_body
        assert f"{expected_w}".encode("ascii") in raw_body
        assert f"{expected_h}".encode("ascii") in raw_body
        assert out.width == expected_w
        assert out.height == expected_h
        assert out.aspect_ratio == ratio
        assert out.model_name == "@cf/black-forest-labs/flux-2-klein-4b"

    # 1:1 continues using FLUX.1 schnell JSON endpoint
    sq = provider.generate_image(
        ImageGenerationInput(
            original_prompt="Neon mountain skyline",
            normalized_prompt="Neon mountain skyline",
            quality="standard",
            aspect_ratio="1:1",
        )
    )
    assert "flux-1-schnell" in str(captured[-1]["url"])
    assert "application/json" in str(captured[-1]["content_type"])
    assert sq.width == 1024 and sq.height == 1024

    # high_quality rejected cleanly for non-1:1 ratios
    with pytest.raises(ProviderExecutionError):
        provider.generate_image(
            ImageGenerationInput(
                original_prompt="Neon mountain skyline",
                normalized_prompt="Neon mountain skyline",
                quality="high_quality",
                aspect_ratio="16:9",
            )
        )

    # End-to-end API route + quote + neuron ledger for 16:9 T2I
    client, SessionLocal, fake_provider, _, _ = phase5_ctx
    _, token = _sync_user(client, "wide-t2i@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    caps = client.get("/api/v1/generations/image/capabilities", headers=headers)
    assert caps.status_code == 200
    assert caps.json()["supported_aspect_ratios"] == [
        "1:1",
        "16:9",
        "9:16",
        "4:3",
        "3:4",
        "3:2",
        "2:3",
    ]

    quote = client.post(
        "/api/v1/generations/quote",
        headers=headers,
        json={"media_type": "image", "quality": "standard", "aspect_ratio": "16:9"},
    )
    assert quote.status_code == 200
    assert quote.json()["credit_cost"] == 5
    assert quote.json()["balance_after"] == 15

    resp = client.post(
        "/api/v1/generations/image",
        headers={**headers, "Idempotency-Key": "t2i-16-9"},
        json={"prompt": "Wide sunset valley road", "quality": "standard", "aspect_ratio": "16:9"},
    )
    assert resp.status_code == 202
    assert resp.json()["remaining_balance"] == 15

    job_id = resp.json()["job"]["id"]
    status_res = client.get(f"/api/v1/generations/{job_id}/status", headers=headers)
    assert status_res.status_code == 200
    job = status_res.json()["job"]
    assert job["status"] == "completed"
    assert job["model_name"] == "@cf/black-forest-labs/flux-2-klein-4b"
    assert job["credit_cost"] == 5
    assert job["media"] is not None
    assert job["media"]["width"] == 1280 and job["media"]["height"] == 720
    assert job["media"]["aspect_ratio"] == "16:9"
    assert fake_provider.generated_calls[-1].aspect_ratio == "16:9"
    assert fake_provider.generated_calls[-1].quality == "standard"

    with SessionLocal() as db:
        used, breakdown = get_cf_neuron_usage(db)
        assert breakdown.get("text_to_image_klein", 0) == 105
        assert used >= 105
