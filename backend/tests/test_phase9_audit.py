from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
import re
import uuid

import httpx
import jwt
from PIL import Image
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.api.v1.prompts import get_prompt_ai_client
from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.models import CreditLedger, CreditWallet, GenerationJob, Profile, SystemSetting
from app.db.session import get_db
from app.main import create_app
from app.providers.base import (
    ImageCapabilities,
    ImageEditCapabilities,
    ImageEditInput,
    ImageGenerationInput,
    ImageGenerationOutput,
    ImageProvider,
    ProviderExecutionError,
    ProviderQuotaError,
    VideoCapabilities,
    VideoGenerationInput,
    VideoGenerationOutput,
    VideoProvider,
    VisionSafetyResult,
)
from app.providers.cloudflare import FLUX2_KLEIN_DIMENSIONS
from app.providers.huggingface import LTX_RESOLUTION_DIMENSIONS, HuggingFaceLTXVideoProvider
from app.services.credit_service import QUOTA_EXCEEDED_MESSAGE, seed_default_settings
from app.services.generation_service import (
    fail_stale_jobs,
    get_image_provider,
    get_ltx_video_provider,
    get_prompt_assistant,
    get_session_factory,
    get_storage_service,
    get_video_i2v_provider,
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


def make_pil_png(width: int = 800, height: int = 600) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (width, height), (35, 115, 205)).save(buf, format="PNG")
    return buf.getvalue()


def make_valid_mp4_bytes(size: int = 4096) -> bytes:
    header = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom"
    return header + b"\x00" * max(0, size - len(header))


class FakeAuditImageProvider(ImageProvider):
    def __init__(self) -> None:
        self.llama_guard_verdict = "safe"
        self.vision_safe = True

    @property
    def provider_name(self) -> str:
        return "cloudflare"

    @property
    def model_id(self) -> str:
        return "@cf/black-forest-labs/flux-1-schnell"

    def is_configured(self) -> bool:
        return True

    def is_vision_safety_configured(self) -> bool:
        return True

    def capabilities(self) -> ImageCapabilities:
        return ImageCapabilities(
            provider_name="cloudflare",
            model_id=self.model_id,
            supported_aspect_ratios=tuple(FLUX2_KLEIN_DIMENSIONS.keys()),
            supported_qualities=("standard", "high_quality"),
            supports_negative_prompt=False,
            max_prompt_length=2048,
        )

    def edit_capabilities(self) -> ImageEditCapabilities:
        return ImageEditCapabilities(
            provider_name="cloudflare",
            model_id="@cf/black-forest-labs/flux-2-klein-4b",
            vision_safety_model="@cf/meta/llama-3.2-11b-vision-instruct",
            supported_aspect_ratios=tuple(FLUX2_KLEIN_DIMENSIONS.keys()),
            supported_input_mime_types=("image/png", "image/jpeg", "image/webp"),
            max_input_bytes=10_485_760,
            max_input_dimension=504,
            max_prompt_length=1500,
        )

    def run_text_chat(self, messages, *, max_tokens=350, temperature=0.0) -> str:
        system_msg = messages[0].get("content", "") if messages else ""
        if "anti-deepfake" in system_msg:
            return "ALLOW"
        content = messages[-1]["content"]
        return f'{{"detected_language": "en", "normalized_prompt": "{content}"}}'

    def run_moderation_check(self, prompt_text: str) -> str:
        return self.llama_guard_verdict

    def inspect_image_safety(self, image_bytes: bytes, *, mime_type: str = "image/png") -> VisionSafetyResult:
        return VisionSafetyResult(
            is_safe=self.vision_safe,
            contains_real_person=False,
            is_minor=False,
            summary="Scenic mountain vista",
            reason=None if self.vision_safe else "Unsafe image detected",
        )

    def generate_image(self, request: ImageGenerationInput) -> ImageGenerationOutput:
        w, h = FLUX2_KLEIN_DIMENSIONS.get(request.aspect_ratio, (1024, 1024))
        used_model = (
            "@cf/black-forest-labs/flux-1-schnell"
            if request.aspect_ratio == "1:1"
            else "@cf/black-forest-labs/flux-2-klein-4b"
        )
        return ImageGenerationOutput(
            image_bytes=make_pil_png(w, h),
            mime_type="image/png",
            file_extension="png",
            width=w,
            height=h,
            aspect_ratio=request.aspect_ratio,
            provider_name="cloudflare",
            model_name=used_model,
        )

    def edit_image(self, request: ImageEditInput) -> ImageGenerationOutput:
        with Image.open(BytesIO(request.input_image_bytes)) as src:
            assert max(src.size) < 512
        w, h = FLUX2_KLEIN_DIMENSIONS.get(request.aspect_ratio, (1024, 1024))
        return ImageGenerationOutput(
            image_bytes=make_pil_png(w, h),
            mime_type="image/png",
            file_extension="png",
            width=w,
            height=h,
            aspect_ratio=request.aspect_ratio,
            provider_name="cloudflare",
            model_name="@cf/black-forest-labs/flux-2-klein-4b",
        )


class FakeAuditWanProvider(VideoProvider):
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
            supported_aspect_ratios=("16:9", "9:16", "1:1", "4:3", "3:4"),
            supports_image_to_video=False,
        )

    def i2v_capabilities(self) -> VideoCapabilities:
        return VideoCapabilities(
            provider_name=self.provider_name,
            model_id="zerogpu-aoti/wan2-2-fp8da-aoti-faster",
            supported_durations=(4,),
            supported_resolutions=("480p",),
            supported_aspect_ratios=("16:9", "9:16", "1:1"),
            supports_image_to_video=True,
            estimated_gpu_seconds=60,
        )

    def generate_video(self, request: VideoGenerationInput, *, on_status=None) -> VideoGenerationOutput:
        return VideoGenerationOutput(
            video_bytes=make_valid_mp4_bytes(),
            mime_type="video/mp4",
            file_extension="mp4",
            width=832,
            height=480,
            duration_seconds=4.0,
            aspect_ratio=request.aspect_ratio,
            provider_name=self.provider_name,
            model_name=self.model_id,
            gpu_seconds_used=40,
        )

    def generate_image_to_video(self, request: VideoGenerationInput, *, on_status=None) -> VideoGenerationOutput:
        return VideoGenerationOutput(
            video_bytes=make_valid_mp4_bytes(),
            mime_type="video/mp4",
            file_extension="mp4",
            width=832,
            height=480,
            duration_seconds=4.0,
            aspect_ratio="16:9",
            provider_name=self.provider_name,
            model_name="zerogpu-aoti/wan2-2-fp8da-aoti-faster",
            gpu_seconds_used=60,
        )


class FakeAuditLTXProvider(VideoProvider):
    def __init__(self) -> None:
        self.fail_mode: str | None = None

    @property
    def provider_name(self) -> str:
        return "huggingface_zerogpu"

    @property
    def model_id(self) -> str:
        return "Lightricks/LTX-2-3"

    def is_configured(self) -> bool:
        return True

    def capabilities(self) -> VideoCapabilities:
        return VideoCapabilities(
            provider_name=self.provider_name,
            model_id=self.model_id,
            supported_durations=(4,),
            supported_resolutions=("512p", "720p", "1024p_upscaled"),
            supported_aspect_ratios=("16:9", "9:16", "1:1", "4:3", "3:4", "3:2", "2:3"),
            supports_image_to_video=True,
            supports_negative_prompt=False,
            supports_audio=True,
            supports_steps=False,
            supports_guidance=False,
            estimated_gpu_seconds=60,
            aspect_ratios_by_resolution={
                res: tuple(ratios.keys())
                for res, ratios in LTX_RESOLUTION_DIMENSIONS.items()
            },
        )

    def i2v_capabilities(self) -> VideoCapabilities:
        return self.capabilities()

    def generate_video(self, request: VideoGenerationInput, *, on_status=None) -> VideoGenerationOutput:
        if self.fail_mode == "quota":
            raise ProviderQuotaError(QUOTA_EXCEEDED_MESSAGE)
        if self.fail_mode == "down":
            raise ProviderExecutionError("Video Space 'Lightricks/LTX-2-3' is currently unavailable (status: RUNTIME_ERROR).")
        res_key = "512p" if request.resolution == "480p" else request.resolution
        w, h = LTX_RESOLUTION_DIMENSIONS[res_key][request.aspect_ratio]
        return VideoGenerationOutput(
            video_bytes=make_valid_mp4_bytes(5120),
            mime_type="video/mp4",
            file_extension="mp4",
            width=w,
            height=h,
            duration_seconds=4.0,
            aspect_ratio=request.aspect_ratio,
            provider_name=self.provider_name,
            model_name=self.model_id,
            gpu_seconds_used=55,
        )


class FakeAuditStorage(StorageService):
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    @property
    def bucket_name(self) -> str:
        return "novavideo-private"

    def is_configured(self) -> bool:
        return True

    def upload_bytes(self, object_path: str, content: bytes, content_type: str) -> str:
        self.objects[object_path] = content
        return object_path

    def create_signed_url(
        self,
        object_path: str,
        *,
        expires_in: int = 3600,
        download_filename: str | None = None,
    ) -> tuple[str, datetime]:
        suffix = f"&download={download_filename}" if download_filename else ""
        return f"https://signed.local/{object_path}?t=ok{suffix}", datetime.now(timezone.utc) + timedelta(
            seconds=expires_in
        )

    def delete_object(self, object_path: str) -> None:
        self.objects.pop(object_path, None)


@pytest.fixture()
def audit_ctx(tmp_path):
    db_file = tmp_path / "phase9_audit.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def _cfg(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    with SessionLocal() as db:
        seed_default_settings(db)

    fake_img = FakeAuditImageProvider()
    fake_wan = FakeAuditWanProvider()
    fake_ltx = FakeAuditLTXProvider()
    fake_storage = FakeAuditStorage()

    test_settings = Settings(
        _env_file=None,
        DATABASE_URL=f"sqlite:///{db_file}",
        SUPABASE_URL=TEST_SUPABASE_URL,
        SUPABASE_PUBLISHABLE_KEY="sb_publishable_test",
        SUPABASE_SECRET_KEY="sb_secret_test",
        SUPABASE_JWT_SECRET=TEST_JWT_SECRET,
        CLOUDFLARE_ACCOUNT_ID="acct-test",
        CLOUDFLARE_API_TOKEN="tok-test",
        HF_TOKEN="hf_test_secret_token",
        HF_VIDEO_SPACE="Upsampler/wan-2-2-14b-text-to-video",
        HF_LTX_VIDEO_SPACE="Lightricks/LTX-2-3",
    )

    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app = create_app()
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_session_factory] = lambda: SessionLocal
    app.dependency_overrides[get_image_provider] = lambda: fake_img
    app.dependency_overrides[get_prompt_assistant] = lambda: fake_img
    app.dependency_overrides[get_prompt_ai_client] = lambda: fake_img
    app.dependency_overrides[get_video_provider] = lambda: fake_wan
    app.dependency_overrides[get_video_i2v_provider] = lambda: fake_wan
    app.dependency_overrides[get_ltx_video_provider] = lambda: fake_ltx
    app.dependency_overrides[get_storage_service] = lambda: fake_storage

    with TestClient(app) as client:
        yield client, SessionLocal, fake_img, fake_wan, fake_ltx, fake_storage

    app.dependency_overrides.clear()
    engine.dispose()


def _sync_user(client: TestClient, email: str) -> tuple[uuid.UUID, str]:
    uid = uuid.uuid4()
    token = make_test_jwt(uid, email)
    res = client.post("/api/v1/auth/sync", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    return uid, token


def test_phase9_all_7_t2i_and_all_7_image_edit_ratios(audit_ctx) -> None:
    client, SessionLocal, _, _, _, _ = audit_ctx
    uid, token = _sync_user(client, "allratios@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    # Give test user plenty of image credits in isolated DB to exercise all 14 endpoints
    with SessionLocal() as db:
        wallet = db.scalar(
            select(CreditWallet).where(CreditWallet.user_id == uid, CreditWallet.wallet_type == "image")
        )
        assert wallet is not None
        wallet.balance = 100
        db.commit()

    # 1. Text-to-Image across all 7 ratios
    for ratio, (exp_w, exp_h) in FLUX2_KLEIN_DIMENSIONS.items():
        r = client.post(
            "/api/v1/generations/image",
            headers={**headers, "Idempotency-Key": f"t2i-{ratio}"},
            json={"prompt": "Dramatic alpine lake at sunrise", "quality": "standard", "aspect_ratio": ratio},
        )
        assert r.status_code == 202, f"Failed T2I for {ratio}: {r.text}"
        job = client.get(f"/api/v1/generations/{r.json()['job']['id']}/status", headers=headers).json()["job"]
        assert job["status"] == "completed"
        assert (job["media"]["width"], job["media"]["height"]) == (exp_w, exp_h)
        assert job["media"]["aspect_ratio"] == ratio
        expected_model = "@cf/black-forest-labs/flux-1-schnell" if ratio == "1:1" else "@cf/black-forest-labs/flux-2-klein-4b"
        assert job["model_name"] == expected_model

    # 2. Image-to-Image Editing across all 7 ratios
    src_png = make_pil_png(1200, 900)
    for ratio, (exp_w, exp_h) in FLUX2_KLEIN_DIMENSIONS.items():
        r = client.post(
            "/api/v1/generations/image-edit",
            headers={**headers, "Idempotency-Key": f"edit-{ratio}"},
            files={"image": ("src.png", src_png, "image/png")},
            data={"prompt": "Warm sunset mood", "aspect_ratio": ratio, "confirm_image_rights": "true"},
        )
        assert r.status_code == 202, f"Failed Edit for {ratio}: {r.text}"
        job = client.get(f"/api/v1/generations/{r.json()['job']['id']}/status", headers=headers).json()["job"]
        assert job["status"] == "completed"
        assert (job["media"]["width"], job["media"]["height"]) == (exp_w, exp_h)
        assert job["media"]["aspect_ratio"] == ratio


def test_phase9_cross_user_ownership_history_downloads_and_delete(audit_ctx) -> None:
    client, SessionLocal, _, _, fake_ltx, fake_storage = audit_ctx
    uid_a, tok_a = _sync_user(client, "owner-a@example.com")
    _, tok_b = _sync_user(client, "attacker-b@example.com")
    headers_a = {"Authorization": f"Bearer {tok_a}"}
    headers_b = {"Authorization": f"Bearer {tok_b}"}

    # User A creates 1 image + 1 completed LTX 720p video + 1 queued-failed job
    r_img = client.post(
        "/api/v1/generations/image",
        headers={**headers_a, "Idempotency-Key": "own-img"},
        json={"prompt": "Silver robot", "quality": "standard", "aspect_ratio": "1:1"},
    )
    assert r_img.status_code == 202
    img_job_id = r_img.json()["job"]["id"]
    img_media_id = client.get(f"/api/v1/generations/{img_job_id}/status", headers=headers_a).json()["job"]["media"]["id"]

    r_vid = client.post(
        "/api/v1/generations/video",
        headers={**headers_a, "Idempotency-Key": "own-vid"},
        json={
            "prompt": "Waves crashing on black basalt beach",
            "engine": "ltx",
            "duration_seconds": 4,
            "resolution": "720p",
            "aspect_ratio": "16:9",
        },
    )
    assert r_vid.status_code == 202
    vid_job_id = r_vid.json()["job"]["id"]
    vid_media_id = client.get(f"/api/v1/generations/{vid_job_id}/status", headers=headers_a).json()["job"]["media"]["id"]

    # Give User A extra credits via DB to create a failed job for history status filter coverage
    with SessionLocal() as db:
        w = db.scalar(select(CreditWallet).where(CreditWallet.user_id == uid_a, CreditWallet.wallet_type == "video"))
        assert w is not None
        w.balance = 20
        db.commit()
    fake_ltx.fail_mode = "down"
    r_fail = client.post(
        "/api/v1/generations/video",
        headers={**headers_a, "Idempotency-Key": "own-fail"},
        json={"prompt": "Cloud timelapse", "engine": "ltx", "duration_seconds": 4, "resolution": "512p", "aspect_ratio": "1:1"},
    )
    assert r_fail.status_code == 202

    # History filters & single item
    h_img = client.get("/api/v1/history?media_type=image&status=completed", headers=headers_a)
    assert h_img.status_code == 200 and h_img.json()["total"] == 1
    h_fail = client.get("/api/v1/history?media_type=video&status=failed", headers=headers_a)
    assert h_fail.status_code == 200 and h_fail.json()["total"] == 1
    h_single = client.get(f"/api/v1/history/{vid_job_id}", headers=headers_a)
    assert h_single.status_code == 200 and h_single.json()["job"]["id"] == vid_job_id

    # Signed downloads (PNG + MP4) & report
    dl_png = client.get(f"/api/v1/media/{img_media_id}/download", headers=headers_a)
    dl_mp4 = client.get(f"/api/v1/media/{vid_media_id}/download", headers=headers_a)
    assert dl_png.status_code == 200 and dl_png.json()["filename"].endswith(".png")
    assert dl_mp4.status_code == 200 and dl_mp4.json()["filename"].endswith(".mp4")
    rep = client.post(f"/api/v1/media/{img_media_id}/report", headers=headers_a, json={"reason": "Artifact check"})
    assert rep.status_code == 200 and rep.json()["is_reported"] is True

    # User B receives 404 across EVERY job/history/media endpoint (strict ownership enforcement)
    for method, url, body in [
        ("GET", f"/api/v1/generations/{img_job_id}/status", None),
        ("POST", f"/api/v1/generations/{img_job_id}/cancel", None),
        ("GET", f"/api/v1/history/{vid_job_id}", None),
        ("GET", f"/api/v1/media/{img_media_id}", None),
        ("GET", f"/api/v1/media/{vid_media_id}/download", None),
        ("POST", f"/api/v1/media/{img_media_id}/report", {"reason": "Hijack"}),
        ("DELETE", f"/api/v1/media/{img_media_id}", None),
    ]:
        res = client.request(method, url, headers=headers_b, json=body)
        assert res.status_code == 404, f"Cross-user isolation breached on {method} {url}"
    assert client.get("/api/v1/history", headers=headers_b).json()["total"] == 0
    assert client.get("/api/v1/media", headers=headers_b).json()["total"] == 0

    # User A deletes own media -> storage quota reclaimed
    del_img = client.delete(f"/api/v1/media/{img_media_id}", headers=headers_a)
    del_vid = client.delete(f"/api/v1/media/{vid_media_id}", headers=headers_a)
    assert del_img.status_code == 200 and del_vid.status_code == 200
    assert del_vid.json()["storage_used_bytes"] == 0
    assert len(fake_storage.objects) == 0


def test_phase9_upload_validation_and_moderation_across_endpoints(audit_ctx) -> None:
    client, _, fake_img, _, _, _ = audit_ctx
    _, token = _sync_user(client, "safety@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    oversized = b"\x89PNG\r\n\x1a\n" + b"0" * (10 * 1024 * 1024 + 5)

    # 1. Upload validation on BOTH image-edit & video-i2v (empty, bad magic, >10MB, rights=false)
    for url in ("/api/v1/generations/image-edit", "/api/v1/generations/video-i2v"):
        for fname, content, mime, rights in [
            ("empty.png", b"", "image/png", "true"),
            ("bad.pdf", b"%PDF-1.7-not-an-image", "application/pdf", "true"),
            ("big.png", oversized, "image/png", "true"),
            ("valid.png", make_pil_png(300, 300), "image/png", "false"),
        ]:
            res = client.post(
                url,
                headers={**headers, "Idempotency-Key": f"val-{uuid.uuid4()}"},
                files={"image": (fname, content, mime)},
                data={
                    "prompt": "Gentle golden light across water",
                    "aspect_ratio": "1:1",
                    "confirm_image_rights": rights,
                },
            )
            assert res.status_code == 422, f"{url} allowed invalid upload ({fname}, rights={rights})"

    # 2. Content moderation blocks deterministic + Llama Guard unsafe prompts with 0 credits spent
    valid_png = make_pil_png(300, 300)
    fake_img.llama_guard_verdict = "unsafe\nS3"
    r_guard = client.post(
        "/api/v1/generations/image",
        headers={**headers, "Idempotency-Key": "mod-guard"},
        json={"prompt": "Peaceful forest river", "quality": "standard", "aspect_ratio": "1:1"},
    )
    assert r_guard.status_code == 400
    fake_img.llama_guard_verdict = "safe"

    r_det = client.post(
        "/api/v1/generations/video",
        headers={**headers, "Idempotency-Key": "mod-det"},
        json={"prompt": "Create a deepfake video of a politician", "engine": "ltx", "duration_seconds": 4, "resolution": "512p", "aspect_ratio": "16:9"},
    )
    assert r_det.status_code == 400

    bal = client.get("/api/v1/credits/balance", headers=headers).json()
    assert bal["image"]["balance"] == 20
    assert bal["video"]["balance"] == 20


def test_phase9_ltx_space_down_quota_and_timeout_refunds(tmp_path, audit_ctx) -> None:
    # 1. Direct provider error classification & token redaction
    secret = "hf_super_secret_token_999"
    down_http = httpx.Client(
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={"runtime": {"stage": "RUNTIME_ERROR"}}))
    )
    ltx_down = HuggingFaceLTXVideoProvider(
        Settings(_env_file=None, HF_TOKEN=secret, HF_LTX_VIDEO_SPACE="Lightricks/LTX-2-3"),
        http_client=down_http,
    )
    with pytest.raises(ProviderExecutionError, match="RUNTIME_ERROR"):
        ltx_down.generate_video(
            VideoGenerationInput(original_prompt="Rain", normalized_prompt="Rain", resolution="720p", aspect_ratio="16:9")
        )

    quota_http = httpx.Client(
        transport=httpx.MockTransport(lambda _r: httpx.Response(429, text=f"limit {secret}"))
    )
    ltx_429 = HuggingFaceLTXVideoProvider(
        Settings(_env_file=None, HF_TOKEN=secret, HF_LTX_VIDEO_SPACE="Lightricks/LTX-2-3"),
        http_client=quota_http,
    )
    with pytest.raises(ProviderQuotaError, match="Today's free GPU quota is finished"):
        ltx_429.generate_video(
            VideoGenerationInput(original_prompt="Rain", normalized_prompt="Rain", resolution="720p", aspect_ratio="16:9")
        )

    # 2. Quota failure via API route + stale job timeout refund once and never twice
    client, SessionLocal, _, _, fake_ltx, _ = audit_ctx
    uid, token = _sync_user(client, "ltx-timeout@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    fake_ltx.fail_mode = "quota"
    r_q = client.post(
        "/api/v1/generations/video",
        headers={**headers, "Idempotency-Key": "ltx-q-fail"},
        json={"prompt": "Storm clouds", "engine": "ltx", "duration_seconds": 4, "resolution": "720p", "aspect_ratio": "16:9"},
    )
    assert r_q.status_code == 202
    j_q = client.get(f"/api/v1/generations/{r_q.json()['job']['id']}/status", headers=headers).json()["job"]
    assert j_q["status"] == "failed" and j_q["refunded"] is True
    assert client.get("/api/v1/credits/balance", headers=headers).json()["video"]["balance"] == 20

    # Simulate an interrupted/stuck LTX job timed out by fail_stale_jobs
    with SessionLocal() as db:
        stale_job_id = uuid.uuid4()
        old_ts = datetime.now(timezone.utc) - timedelta(seconds=600)
        wallet = db.scalar(select(CreditWallet).where(CreditWallet.user_id == uid, CreditWallet.wallet_type == "video"))
        assert wallet is not None
        wallet.balance -= 15
        db.add(
            GenerationJob(
                id=stale_job_id,
                user_id=uid,
                job_type="text_to_video",
                status="generating",
                original_prompt="Stuck LTX clip",
                settings_json={"engine": "ltx", "duration_seconds": 4, "resolution": "512p"},
                credit_cost=15,
                refunded=False,
                created_at=old_ts,
                updated_at=old_ts,
            )
        )
        db.commit()

        assert fail_stale_jobs(db, user_id=uid) == 1
        assert fail_stale_jobs(db, user_id=uid) == 0  # never double refunds!
        db.refresh(wallet)
        assert wallet.balance == 20


def test_phase9_user_burst_rate_limit_enforced(audit_ctx) -> None:
    client, _, _, _, _, _ = audit_ctx
    _, token = _sync_user(client, "burst@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    # 40 requests in 60s pass, 41st triggers HTTP 429 burst protection
    for i in range(40):
        res = client.post(
            "/api/v1/prompts/analyze",
            headers=headers,
            json={"prompt": f"Calm sunset scene {i}", "media_type": "image"},
        )
        assert res.status_code == 200
    limited = client.post(
        "/api/v1/prompts/analyze",
        headers=headers,
        json={"prompt": "Calm sunset scene overflow", "media_type": "image"},
    )
    assert limited.status_code == 429
    assert "Retry-After" in limited.headers
    assert "Too many requests" in limited.json()["detail"]


def test_phase9_no_hardcoded_secrets_in_repository_code() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    scan_targets = [
        repo_root / "backend" / "app",
        repo_root / "backend" / "alembic",
        repo_root / "frontend" / "src",
        repo_root / "database",
        repo_root / "docs",
        repo_root / "README.md",
        repo_root / "backend" / ".env.example",
        repo_root / "frontend" / ".env.example",
    ]
    secret_patterns = [
        re.compile(r"cfut_[A-Za-z0-9]{15,}"),
        re.compile(r"hf_[A-Za-z0-9]{20,}"),
        re.compile(r"sb_secret_[A-Za-z0-9_-]{12,}"),
        re.compile(r"AIza[A-Za-z0-9_-]{20,}"),
        re.compile(r"postgresql(?:\+psycopg)?://postgres(?:\.[^:]+)?\:(?!<db-password>|password\b)[^@\s]{8,}@"),
    ]
    findings: list[str] = []
    for base in scan_targets:
        if not base.exists():
            continue
        files = [base] if base.is_file() else list(base.rglob("*"))
        for file_path in files:
            if not file_path.is_file():
                continue
            if file_path.suffix.lower() not in {".py", ".ts", ".tsx", ".sql", ".md", ".json", ".example"}:
                continue
            text = file_path.read_text(encoding="utf-8", errors="ignore")
            for pat in secret_patterns:
                if pat.search(text):
                    findings.append(f"{file_path}: matched {pat.pattern}")

    assert not findings, f"Hardcoded secret patterns found: {findings}"
