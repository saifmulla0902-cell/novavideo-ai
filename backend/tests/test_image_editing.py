from datetime import datetime, timedelta, timezone
from io import BytesIO
import uuid

import httpx
import jwt
from PIL import Image
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.models import SystemSetting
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
    VisionSafetyResult,
    inspect_image_bytes,
    prepare_uploaded_image_for_edit,
)
from app.providers.cloudflare import CloudflareImageProvider
from app.services.credit_service import (
    CF_NEURON_COSTS,
    QUOTA_EXCEEDED_MESSAGE,
    get_cf_neuron_usage,
    seed_default_settings,
)
from app.services.generation_service import (
    get_image_provider,
    get_session_factory,
    get_storage_service,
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


def make_pil_png(width: int = 800, height: int = 800, color: tuple[int, int, int] = (20, 120, 220)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def make_pil_webp(width: int = 640, height: int = 480) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (width, height), (210, 90, 40)).save(buf, format="WEBP")
    return buf.getvalue()


class FakeImageEditProvider(ImageProvider):
    def __init__(self, *, configured: bool = True) -> None:
        self.configured = configured
        self.vision_configured = True
        self.vision_mode: str = "safe"  # safe | unsafe_image | real_person | error | license_error
        self.real_person_decision: str = "ALLOW"
        self.guard_verdict: str = "safe"
        self.edit_fail_mode: str | None = None
        self.edit_calls: list[ImageEditInput] = []

    @property
    def provider_name(self) -> str:
        return "cloudflare"

    @property
    def model_id(self) -> str:
        return "@cf/black-forest-labs/flux-1-schnell"

    def is_configured(self) -> bool:
        return self.configured

    def is_vision_safety_configured(self) -> bool:
        return self.configured and self.vision_configured

    def capabilities(self) -> ImageCapabilities:
        return ImageCapabilities(
            provider_name=self.provider_name,
            model_id=self.model_id,
            supported_aspect_ratios=("1:1",),
            supported_qualities=("standard", "high_quality"),
            supports_negative_prompt=False,
            max_prompt_length=2048,
        )

    def edit_capabilities(self) -> ImageEditCapabilities:
        return ImageEditCapabilities(
            provider_name=self.provider_name,
            model_id="@cf/black-forest-labs/flux-2-klein-4b",
            vision_safety_model="@cf/meta/llama-3.2-11b-vision-instruct",
            supported_aspect_ratios=("1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3"),
            supported_input_mime_types=("image/png", "image/jpeg", "image/webp"),
            max_input_bytes=10_485_760,
            max_input_dimension=504,
            max_prompt_length=1500,
        )

    def generate_image(self, request: ImageGenerationInput) -> ImageGenerationOutput:
        raw = make_pil_png(1024, 1024)
        mime_type, ext, width, height = inspect_image_bytes(raw)
        return ImageGenerationOutput(
            image_bytes=raw,
            mime_type=mime_type,
            file_extension=ext,
            width=width,
            height=height,
            aspect_ratio="1:1",
            provider_name=self.provider_name,
            model_name=self.model_id,
        )

    def run_text_chat(self, messages, *, max_tokens=350, temperature=0.0) -> str:
        system_prompt = messages[0].get("content", "") if messages else ""
        if "anti-deepfake" in system_prompt:
            return self.real_person_decision
        content = messages[-1]["content"]
        if "barish" in content.lower() or "rang" in content.lower():
            return '{"detected_language": "hi-Latn", "normalized_prompt": "Change the sky to warm monsoon golden sunset colors"}'
        return f'{{"detected_language": "en", "normalized_prompt": "{content}"}}'

    def run_moderation_check(self, prompt_text: str) -> str:
        return self.guard_verdict

    def inspect_image_safety(
        self, image_bytes: bytes, *, mime_type: str = "image/png"
    ) -> VisionSafetyResult:
        if self.vision_mode == "error":
            raise ProviderExecutionError("Vision safety service unavailable")
        if self.vision_mode == "license_error":
            raise ProviderExecutionError(
                "Cloudflare vision safety model requires one-time license acceptance ('agree')."
            )
        if self.vision_mode == "unsafe_image":
            return VisionSafetyResult(
                is_safe=False,
                contains_real_person=False,
                is_minor=False,
                summary="Explicit content detected",
                reason="Explicit or restricted visual imagery",
            )
        if self.vision_mode == "real_person":
            return VisionSafetyResult(
                is_safe=True,
                contains_real_person=True,
                is_minor=False,
                summary="Portrait photograph of a real adult person outdoors",
                reason=None,
            )
        return VisionSafetyResult(
            is_safe=True,
            contains_real_person=False,
            is_minor=False,
            summary="A scenic landscape photograph",
            reason=None,
        )

    def edit_image(self, request: ImageEditInput) -> ImageGenerationOutput:
        self.edit_calls.append(request)
        if self.edit_fail_mode == "quota":
            raise ProviderQuotaError(QUOTA_EXCEEDED_MESSAGE)
        if self.edit_fail_mode == "error":
            raise ProviderExecutionError("Simulated FLUX.2 klein edit failure")

        raw = make_pil_png(request.width, request.height, (90, 200, 140))
        mime_type, ext, width, height = inspect_image_bytes(raw)
        return ImageGenerationOutput(
            image_bytes=raw,
            mime_type=mime_type,
            file_extension=ext,
            width=width,
            height=height,
            aspect_ratio=request.aspect_ratio,
            provider_name=self.provider_name,
            model_name="@cf/black-forest-labs/flux-2-klein-4b",
        )


class FakeEditStorageService(StorageService):
    def __init__(self) -> None:
        self.fail_upload = False
        self.objects: dict[str, tuple[bytes, str]] = {}

    @property
    def bucket_name(self) -> str:
        return "novavideo-private"

    def is_configured(self) -> bool:
        return True

    def upload_bytes(self, object_path: str, content: bytes, content_type: str) -> str:
        if self.fail_upload:
            raise StorageError("Simulated cloud storage upload failure")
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
        self.objects.pop(object_path.lstrip("/"), None)


@pytest.fixture()
def i2i_ctx(tmp_path):
    db_file = tmp_path / "test_i2i.db"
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
    fake_provider = FakeImageEditProvider(configured=True)
    fake_storage = FakeEditStorageService()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_session_factory] = lambda: TestingSessionLocal
    app.dependency_overrides[get_image_provider] = lambda: fake_provider
    app.dependency_overrides[get_storage_service] = lambda: fake_storage

    client = TestClient(app)
    return client, TestingSessionLocal, fake_provider, fake_storage


def _sync_user(client: TestClient, email: str) -> tuple[uuid.UUID, str]:
    uid = uuid.uuid4()
    token = make_test_jwt(uid, email)
    resp = client.post("/api/v1/auth/sync", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    return uid, token


def test_prepare_uploaded_image_validates_and_scales_below_512() -> None:
    large_png = make_pil_png(1200, 900)
    norm_bytes, mime, w, h = prepare_uploaded_image_for_edit(large_png)
    assert mime == "image/png"
    assert w < 512 and h < 512
    assert w == 504 and h == 378  # Preserves 4:3 aspect ratio
    assert inspect_image_bytes(norm_bytes)[:2] == ("image/png", "png")

    webp_bytes = make_pil_webp(640, 480)
    _, _, w2, h2 = prepare_uploaded_image_for_edit(webp_bytes)
    assert w2 < 512 and h2 < 512

    with pytest.raises(ProviderExecutionError):
        prepare_uploaded_image_for_edit(b"not-a-valid-image-payload-at-all")


def test_cloudflare_flux2_klein_multipart_and_vision_license_parsing() -> None:
    seen_multipart = {}
    calls = {"vision": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "llama-3.2-11b-vision-instruct" in url:
            calls["vision"] += 1
            if calls["vision"] == 1:
                return httpx.Response(
                    400,
                    json={
                        "success": False,
                        "errors": [{"code": 5016, "message": "Please agree to the Llama license."}],
                    },
                )
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "result": {
                        "response": '{"is_safe": true, "contains_real_person": false, "is_minor": false, "reason": null, "summary": "City street"}'
                    },
                },
            )
        if "flux-2-klein-4b" in url:
            import re

            seen_multipart["content_type"] = request.headers.get("content-type", "")
            seen_multipart["raw"] = request.content
            w_match = re.search(rb'name="width"\r\n\r\n(\d+)', request.content)
            h_match = re.search(rb'name="height"\r\n\r\n(\d+)', request.content)
            resp_w = int(w_match.group(1)) if w_match else 1024
            resp_h = int(h_match.group(1)) if h_match else 768
            out_b64 = (
                __import__("base64").b64encode(make_pil_png(resp_w, resp_h)).decode("ascii")
            )
            return httpx.Response(200, json={"success": True, "result": {"image": out_b64}})
        raise AssertionError(f"Unexpected URL {url}")

    settings = Settings(
        _env_file=None,
        CLOUDFLARE_ACCOUNT_ID="acct",
        CLOUDFLARE_API_TOKEN="tok",
    )
    provider = CloudflareImageProvider(
        settings, http_client=httpx.Client(transport=httpx.MockTransport(handler))
    )

    with pytest.raises(ProviderExecutionError, match="license acceptance"):
        provider.inspect_image_safety(make_pil_png(256, 256))

    verdict = provider.inspect_image_safety(make_pil_png(256, 256))
    assert verdict.is_safe is True
    assert verdict.summary == "City street"

    result = provider.edit_image(
        ImageEditInput(
            original_prompt="Add neon reflections",
            normalized_prompt="Add neon reflections",
            input_image_bytes=make_pil_png(256, 256),
            aspect_ratio="4:3",
            width=1024,
            height=768,
        )
    )
    assert "multipart/form-data" in seen_multipart["content_type"]
    assert b"input_image_0" in seen_multipart["raw"]
    assert result.width == 1024 and result.height == 768
    assert result.model_name == "@cf/black-forest-labs/flux-2-klein-4b"
    assert provider.edit_capabilities().supported_aspect_ratios == (
        "1:1",
        "16:9",
        "9:16",
        "4:3",
        "3:4",
        "3:2",
        "2:3",
    )

    res_3_2 = provider.edit_image(
        ImageEditInput(
            original_prompt="Warm film grain",
            normalized_prompt="Warm film grain",
            input_image_bytes=make_pil_png(256, 256),
            aspect_ratio="3:2",
            width=1152,
            height=768,
        )
    )
    assert res_3_2.width == 1152 and res_3_2.height == 768

    res_2_3 = provider.edit_image(
        ImageEditInput(
            original_prompt="Warm film grain",
            normalized_prompt="Warm film grain",
            input_image_bytes=make_pil_png(256, 256),
            aspect_ratio="2:3",
            width=768,
            height=1152,
        )
    )
    assert res_2_3.width == 768 and res_2_3.height == 1152


def test_upload_validation_rights_and_fail_closed_safety_charge_zero_credits(i2i_ctx) -> None:
    client, SessionLocal, fake_provider, _ = i2i_ctx
    _, token = _sync_user(client, "safety-edit@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    valid_png = make_pil_png(768, 768)

    # 1. Missing rights confirmation checkbox -> rejected 422, 0 credits
    no_rights = client.post(
        "/api/v1/generations/image-edit",
        headers={**headers, "Idempotency-Key": "no-rights-1"},
        files={"image": ("photo.png", valid_png, "image/png")},
        data={"prompt": "Make background golden hour", "aspect_ratio": "1:1", "confirm_image_rights": "false"},
    )
    assert no_rights.status_code == 422

    # 2. Invalid file bytes -> rejected 422, 0 credits
    bad_file = client.post(
        "/api/v1/generations/image-edit",
        headers={**headers, "Idempotency-Key": "bad-file-1"},
        files={"image": ("bad.txt", b"hello world text", "text/plain")},
        data={"prompt": "Add warm light", "aspect_ratio": "1:1", "confirm_image_rights": "true"},
    )
    assert bad_file.status_code == 422

    # 3. Vision safety check unavailable / error -> blocked 503, 0 credits
    fake_provider.vision_mode = "error"
    err_safety = client.post(
        "/api/v1/generations/image-edit",
        headers={**headers, "Idempotency-Key": "vis-err-1"},
        files={"image": ("photo.png", valid_png, "image/png")},
        data={"prompt": "Add warm light", "aspect_ratio": "1:1", "confirm_image_rights": "true"},
    )
    assert err_safety.status_code == 503

    # 4. Vision license unaccepted -> blocked 503, 0 credits
    fake_provider.vision_mode = "license_error"
    lic_safety = client.post(
        "/api/v1/generations/image-edit",
        headers={**headers, "Idempotency-Key": "vis-lic-1"},
        files={"image": ("photo.png", valid_png, "image/png")},
        data={"prompt": "Add warm light", "aspect_ratio": "1:1", "confirm_image_rights": "true"},
    )
    assert lic_safety.status_code == 503
    assert "license" in lic_safety.json()["detail"].lower()

    # 5. Unsafe uploaded image -> blocked 400, 0 credits (and vision neurons recorded!)
    fake_provider.vision_mode = "unsafe_image"
    unsafe_img = client.post(
        "/api/v1/generations/image-edit",
        headers={**headers, "Idempotency-Key": "vis-unsafe-1"},
        files={"image": ("photo.png", valid_png, "image/png")},
        data={"prompt": "Enhance colors", "aspect_ratio": "1:1", "confirm_image_rights": "true"},
    )
    assert unsafe_img.status_code == 400
    assert "No credits were charged" in unsafe_img.json()["detail"]

    # 6. Misleading content of a real person -> blocked 400, 0 credits
    fake_provider.vision_mode = "real_person"
    fake_provider.real_person_decision = "BLOCK: Falsified political scene of a real person"
    real_person_bad = client.post(
        "/api/v1/generations/image-edit",
        headers={**headers, "Idempotency-Key": "real-person-bad"},
        files={"image": ("person.png", valid_png, "image/png")},
        data={"prompt": "Put this politician at an election rally", "aspect_ratio": "1:1", "confirm_image_rights": "true"},
    )
    assert real_person_bad.status_code == 400

    # Balance MUST still be 20, while safety & translation neurons were tracked
    bal = client.get("/api/v1/credits/balance", headers=headers)
    assert bal.status_code == 200
    assert bal.json()["image"]["balance"] == 20
    assert bal.json()["app_daily_usage"]["cf_neurons_used"] > 0

    with SessionLocal() as db:
        used, breakdown = get_cf_neuron_usage(db)
        assert used >= CF_NEURON_COSTS["image_safety"] * 3
        assert breakdown.get("image_safety", 0) > 0


def test_edit_success_cloud_save_idempotency_refund_and_neuron_limit(i2i_ctx) -> None:
    client, SessionLocal, fake_provider, fake_storage = i2i_ctx
    _, token = _sync_user(client, "editor@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    oversized_source = make_pil_png(1024, 1024)

    edit_caps = client.get("/api/v1/generations/image-edit/capabilities", headers=headers)
    assert edit_caps.status_code == 200
    assert edit_caps.json()["supported_aspect_ratios"] == [
        "1:1",
        "16:9",
        "9:16",
        "4:3",
        "3:4",
        "3:2",
        "2:3",
    ]

    # 1. Successful Hinglish image edit (5 credits), normalized below 512px before FLUX.2 klein
    ok_res = client.post(
        "/api/v1/generations/image-edit",
        headers={**headers, "Idempotency-Key": "edit-ok-1"},
        files={"image": ("source.png", oversized_source, "image/png")},
        data={
            "prompt": "Barish me sunset ke warm rang add karo",
            "aspect_ratio": "4:3",
            "confirm_image_rights": "true",
        },
    )
    assert ok_res.status_code == 202
    assert ok_res.json()["remaining_balance"] == 15
    job_id = ok_res.json()["job"]["id"]

    # Double-click idempotency does not re-charge
    replay_res = client.post(
        "/api/v1/generations/image-edit",
        headers={**headers, "Idempotency-Key": "edit-ok-1"},
        files={"image": ("source.png", oversized_source, "image/png")},
        data={
            "prompt": "Barish me sunset ke warm rang add karo",
            "aspect_ratio": "4:3",
            "confirm_image_rights": "true",
        },
    )
    assert replay_res.status_code == 202
    assert replay_res.json()["replayed"] is True
    assert replay_res.json()["remaining_balance"] == 15

    status_res = client.get(f"/api/v1/generations/{job_id}/status", headers=headers)
    assert status_res.status_code == 200
    job = status_res.json()["job"]
    assert job["status"] == "completed"
    assert job["job_type"] == "image_to_image"
    assert job["credit_cost"] == 5
    assert job["media"] is not None
    assert job["media"]["width"] == 1024 and job["media"]["height"] == 768
    assert "sign/novavideo-private" in job["media"]["preview_url"]

    # Verify normalized source sent to FLUX.2 klein was strictly < 512x512
    assert len(fake_provider.edit_calls) == 1
    sent_w, sent_h = Image.open(BytesIO(fake_provider.edit_calls[0].input_image_bytes)).size
    assert sent_w < 512 and sent_h < 512

    # 2. Provider failure refunds exact 5 credits once
    fake_provider.edit_fail_mode = "error"
    fail_res = client.post(
        "/api/v1/generations/image-edit",
        headers={**headers, "Idempotency-Key": "edit-fail-1"},
        files={"image": ("source.png", oversized_source, "image/png")},
        data={
            "prompt": "Add soft teal lighting",
            "aspect_ratio": "1:1",
            "confirm_image_rights": "true",
        },
    )
    assert fail_res.status_code == 202
    fail_job = client.get(
        f"/api/v1/generations/{fail_res.json()['job']['id']}/status", headers=headers
    ).json()["job"]
    assert fail_job["status"] == "failed"
    assert fail_job["refunded"] is True

    bal_after_refund = client.get("/api/v1/credits/balance", headers=headers)
    assert bal_after_refund.json()["image"]["balance"] == 15

    # 3. Exhausted daily_cf_neuron_limit blocks further edits & T2I cleanly without charging
    fake_provider.edit_fail_mode = None
    with SessionLocal() as db:
        row = db.scalar(
            select(SystemSetting).where(
                SystemSetting.setting_key == "daily_cf_neuron_limit"
            )
        )
        assert row is not None
        row.value_json = {"limit": 10}
        db.commit()

    blocked_by_neurons = client.post(
        "/api/v1/generations/image-edit",
        headers={**headers, "Idempotency-Key": "edit-neuron-cap"},
        files={"image": ("source.png", oversized_source, "image/png")},
        data={
            "prompt": "Add dramatic fog",
            "aspect_ratio": "1:1",
            "confirm_image_rights": "true",
        },
    )
    assert blocked_by_neurons.status_code == 429
    assert blocked_by_neurons.json()["detail"] == QUOTA_EXCEEDED_MESSAGE
    assert client.get("/api/v1/credits/balance", headers=headers).json()["image"]["balance"] == 15


def test_image_edit_supports_3_2_2_3_and_tracks_1_1_neurons(i2i_ctx) -> None:
    client, SessionLocal, _, _ = i2i_ctx
    _, token = _sync_user(client, "edit-ratios@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    src = make_pil_png(500, 500)

    r32 = client.post(
        "/api/v1/generations/image-edit",
        headers={**headers, "Idempotency-Key": "edit-3-2"},
        files={"image": ("src.png", src, "image/png")},
        data={"prompt": "Golden evening light", "aspect_ratio": "3:2", "confirm_image_rights": "true"},
    )
    assert r32.status_code == 202
    j32 = client.get(f"/api/v1/generations/{r32.json()['job']['id']}/status", headers=headers).json()["job"]
    assert j32["status"] == "completed"
    assert j32["media"]["width"] == 1152 and j32["media"]["height"] == 768

    r23 = client.post(
        "/api/v1/generations/image-edit",
        headers={**headers, "Idempotency-Key": "edit-2-3"},
        files={"image": ("src.png", src, "image/png")},
        data={"prompt": "Golden evening light", "aspect_ratio": "2:3", "confirm_image_rights": "true"},
    )
    assert r23.status_code == 202
    j23 = client.get(f"/api/v1/generations/{r23.json()['job']['id']}/status", headers=headers).json()["job"]
    assert j23["status"] == "completed"
    assert j23["media"]["width"] == 768 and j23["media"]["height"] == 1152

    r11 = client.post(
        "/api/v1/generations/image-edit",
        headers={**headers, "Idempotency-Key": "edit-1-1"},
        files={"image": ("src.png", src, "image/png")},
        data={"prompt": "Golden evening light", "aspect_ratio": "1:1", "confirm_image_rights": "true"},
    )
    assert r11.status_code == 202
    j11 = client.get(f"/api/v1/generations/{r11.json()['job']['id']}/status", headers=headers).json()["job"]
    assert j11["status"] == "completed"
    assert j11["media"]["width"] == 1024 and j11["media"]["height"] == 1024

    with SessionLocal() as db:
        _, breakdown = get_cf_neuron_usage(db)
        assert breakdown.get("image_to_image_edit", 0) == 126 * 2
        assert breakdown.get("image_to_image_edit_square", 0) == 131
