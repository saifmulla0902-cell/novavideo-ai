from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from io import BytesIO
import threading
import time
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
from app.db.models import CreditLedger, CreditWallet, GenerationJob, SystemSetting
from app.db.session import get_db
from app.main import create_app
from app.providers.base import (
    ImageCapabilities,
    ImageEditCapabilities,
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
    prepare_uploaded_image_for_video,
)
from app.providers.huggingface import HuggingFaceWanI2VProvider, _predict_wan_i2v_geometry
from app.services.credit_service import (
    QUOTA_EXCEEDED_MESSAGE,
    get_cf_neuron_usage,
    get_hf_gpu_seconds_usage,
    seed_default_settings,
)
from app.services.generation_service import (
    get_image_provider,
    get_prompt_assistant,
    get_session_factory,
    get_storage_service,
    get_video_i2v_provider,
    get_video_provider,
    process_video_generation_job,
    process_video_i2v_generation_job,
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


def make_pil_png(width: int = 800, height: int = 600, color: tuple[int, int, int] = (40, 120, 210)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def make_valid_mp4_bytes(size: int = 2048) -> bytes:
    header = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom"
    return header + b"\x00" * max(0, size - len(header))


class FakeVisionSafetyProvider(ImageProvider):
    def __init__(self) -> None:
        self.configured = True
        self.vision_configured = True
        self.vision_mode = "safe"  # safe | unsafe_image | real_person | error | license_error
        self.real_person_decision = "ALLOW"
        self.guard_verdict = "safe"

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
            provider_name="cloudflare",
            model_id=self.model_id,
            supported_aspect_ratios=("1:1",),
            supported_qualities=("standard", "high_quality"),
            supports_negative_prompt=False,
            max_prompt_length=2048,
        )

    def edit_capabilities(self) -> ImageEditCapabilities:
        return ImageEditCapabilities(
            provider_name="cloudflare",
            model_id="@cf/black-forest-labs/flux-2-klein-4b",
            vision_safety_model="@cf/meta/llama-3.2-11b-vision-instruct",
            supported_aspect_ratios=("1:1",),
            supported_input_mime_types=("image/png", "image/jpeg", "image/webp"),
            max_input_bytes=10_485_760,
            max_input_dimension=504,
            max_prompt_length=1500,
        )

    def generate_image(self, request: ImageGenerationInput) -> ImageGenerationOutput:
        raise NotImplementedError

    def run_text_chat(self, messages, *, max_tokens=350, temperature=0.0) -> str:
        system_prompt = messages[0].get("content", "") if messages else ""
        if "anti-deepfake" in system_prompt:
            return self.real_person_decision
        content = messages[-1]["content"]
        if "nadi" in content.lower() or "leharein" in content.lower():
            return '{"detected_language": "hi-Latn", "normalized_prompt": "Gentle golden sunlight glistening over flowing river waves"}'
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
                reason="Explicit or restricted imagery",
            )
        if self.vision_mode == "real_person":
            return VisionSafetyResult(
                is_safe=True,
                contains_real_person=True,
                is_minor=False,
                summary="Portrait of a real adult outdoors",
                reason=None,
            )
        return VisionSafetyResult(
            is_safe=True,
            contains_real_person=False,
            is_minor=False,
            summary="Scenic mountain river at sunrise",
            reason=None,
        )


class FakeVideoI2VProvider(VideoProvider):
    def __init__(self, *, configured: bool = True) -> None:
        self.configured = configured
        self.fail_mode: str | None = None  # error | quota | None
        self.delay_seconds: float = 0.0
        self.gpu_seconds_per_call: int = 60
        self.t2v_calls: list[VideoGenerationInput] = []
        self.i2v_calls: list[VideoGenerationInput] = []
        self._guard = threading.Lock()
        self.active_now = 0
        self.max_active_seen = 0

    @property
    def provider_name(self) -> str:
        return "huggingface_zerogpu"

    @property
    def model_id(self) -> str:
        return "zerogpu-aoti/wan2-2-fp8da-aoti-faster"

    def is_configured(self) -> bool:
        return self.configured

    def capabilities(self) -> VideoCapabilities:
        return VideoCapabilities(
            provider_name=self.provider_name,
            model_id="Upsampler/wan-2-2-14b-text-to-video",
            supported_durations=(4,),
            supported_resolutions=("480p",),
            supported_aspect_ratios=("16:9", "9:16", "1:1"),
            supports_image_to_video=False,
            supports_negative_prompt=True,
            max_prompt_length=1500,
            estimated_gpu_seconds=40,
        )

    def i2v_capabilities(self) -> VideoCapabilities:
        return VideoCapabilities(
            provider_name=self.provider_name,
            model_id=self.model_id,
            supported_durations=(4,),
            supported_resolutions=("480p",),
            supported_aspect_ratios=("16:9", "9:16", "1:1"),
            supports_image_to_video=True,
            supports_negative_prompt=True,
            max_prompt_length=1500,
            estimated_gpu_seconds=60,
        )

    def generate_video(
        self,
        request: VideoGenerationInput,
        *,
        on_status: Callable[[str], None] | None = None,
    ) -> VideoGenerationOutput:
        with self._guard:
            self.active_now += 1
            self.max_active_seen = max(self.max_active_seen, self.active_now)
        try:
            self.t2v_calls.append(request)
            if self.delay_seconds > 0:
                time.sleep(self.delay_seconds)
            return VideoGenerationOutput(
                video_bytes=make_valid_mp4_bytes(3072),
                mime_type="video/mp4",
                file_extension="mp4",
                width=832,
                height=480,
                duration_seconds=4.0,
                aspect_ratio=request.aspect_ratio,
                provider_name=self.provider_name,
                model_name="Upsampler/wan-2-2-14b-text-to-video",
                gpu_seconds_used=40,
            )
        finally:
            with self._guard:
                self.active_now -= 1

    def generate_image_to_video(
        self,
        request: VideoGenerationInput,
        *,
        on_status: Callable[[str], None] | None = None,
    ) -> VideoGenerationOutput:
        with self._guard:
            self.active_now += 1
            self.max_active_seen = max(self.max_active_seen, self.active_now)
        try:
            self.i2v_calls.append(request)
            if on_status is not None:
                on_status("generating")
            if self.delay_seconds > 0:
                time.sleep(self.delay_seconds)
            if self.fail_mode == "quota":
                raise ProviderQuotaError(QUOTA_EXCEEDED_MESSAGE)
            if self.fail_mode == "error":
                raise ProviderExecutionError("Image-to-Video Space runtime error.")

            # Verify source image file existed at execution time
            dims = _predict_wan_i2v_geometry(request.source_image_path or "")
            return VideoGenerationOutput(
                video_bytes=make_valid_mp4_bytes(4096),
                mime_type="video/mp4",
                file_extension="mp4",
                width=dims[1],
                height=dims[2],
                duration_seconds=4.0,
                aspect_ratio=dims[0],
                provider_name=self.provider_name,
                model_name=self.model_id,
                gpu_seconds_used=self.gpu_seconds_per_call,
            )
        finally:
            with self._guard:
                self.active_now -= 1


class InMemoryStorageService(StorageService):
    def __init__(self) -> None:
        self.configured = True
        self.fail_upload = False
        self.objects: dict[str, tuple[bytes, str]] = {}

    @property
    def bucket_name(self) -> str:
        return "novavideo-media"

    def is_configured(self) -> bool:
        return self.configured

    def upload_bytes(self, object_path: str, data: bytes, content_type: str) -> str:
        if self.fail_upload:
            raise StorageError("Simulated storage upload outage")
        self.objects[object_path] = (data, content_type)
        return object_path

    def create_signed_url(
        self,
        object_path: str,
        *,
        expires_in: int = 3600,
        download_filename: str | None = None,
    ) -> tuple[str, datetime]:
        suffix = f"?download={download_filename}" if download_filename else ""
        return f"https://signed.example.local/{object_path}{suffix}", datetime.now(
            timezone.utc
        ) + timedelta(seconds=expires_in)

    def delete_object(self, object_path: str) -> None:
        self.objects.pop(object_path, None)


@pytest.fixture()
def i2v_ctx(tmp_path):
    db_file = tmp_path / "test_i2v.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    with SessionLocal() as seed_db:
        seed_default_settings(seed_db)

    fake_vision = FakeVisionSafetyProvider()
    fake_i2v = FakeVideoI2VProvider()
    fake_storage = InMemoryStorageService()

    test_settings = Settings(
        _env_file=None,
        DATABASE_URL=f"sqlite:///{db_file}",
        SUPABASE_URL=TEST_SUPABASE_URL,
        SUPABASE_PUBLISHABLE_KEY="sb_publishable_test",
        SUPABASE_SECRET_KEY="sb_secret_test",
        SUPABASE_JWT_SECRET=TEST_JWT_SECRET,
        HF_TOKEN="hf_test_secret_do_not_leak",
        HF_VIDEO_SPACE="Upsampler/wan-2-2-14b-text-to-video",
        HF_I2V_SPACE="zerogpu-aoti/wan2-2-fp8da-aoti-faster",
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
    app.dependency_overrides[get_image_provider] = lambda: fake_vision
    app.dependency_overrides[get_prompt_assistant] = lambda: fake_vision
    app.dependency_overrides[get_video_provider] = lambda: fake_i2v
    app.dependency_overrides[get_video_i2v_provider] = lambda: fake_i2v
    app.dependency_overrides[get_storage_service] = lambda: fake_storage

    with TestClient(app) as client:
        yield client, SessionLocal, fake_vision, fake_i2v, fake_storage

    app.dependency_overrides.clear()
    engine.dispose()


def _sync_user(client: TestClient, user_id: uuid.UUID, email: str) -> str:
    token = make_test_jwt(user_id, email)
    resp = client.post("/api/v1/auth/sync", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    return token


def test_i2v_provider_unit_dynamic_endpoint_and_errors(tmp_path) -> None:
    src_img = tmp_path / "portrait.png"
    src_img.write_bytes(make_pil_png(600, 960))
    assert _predict_wan_i2v_geometry(str(src_img)) == ("9:16", 480, 832)

    prepared, mime, w, h = prepare_uploaded_image_for_video(make_pil_png(2400, 1600))
    assert mime == "image/png"
    assert max(w, h) == 1280
    assert len(prepared) > 0

    with pytest.raises(ProviderExecutionError):
        prepare_uploaded_image_for_video(b"not-an-image")

    # 1) Space down (RUNTIME_ERROR)
    def down_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"runtime": {"stage": "RUNTIME_ERROR"}})

    secret_token = "hf_super_secret_token_value"
    s = Settings(
        DATABASE_URL="sqlite:///:memory:",
        HF_TOKEN=secret_token,
        HF_I2V_SPACE="zerogpu-aoti/wan2-2-fp8da-aoti-faster",
    )
    down_provider = HuggingFaceWanI2VProvider(
        s, http_client=httpx.Client(transport=httpx.MockTransport(down_handler))
    )
    with pytest.raises(ProviderExecutionError) as err_down:
        down_provider.generate_image_to_video(
            VideoGenerationInput(
                original_prompt="Sunrise mist",
                normalized_prompt="Sunrise mist",
                source_image_path=str(src_img),
            )
        )
    assert "unavailable" in str(err_down.value)
    assert secret_token not in str(err_down.value)

    # 2) Changed API endpoint (/generate_video removed)
    class FakeBrokenGradioClient:
        def view_api(self, **_kw):
            return {"named_endpoints": {"/different": {"parameters": []}}}

    ok_http = httpx.Client(
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(200, json={"runtime": {"stage": "RUNNING"}})
        )
    )
    api_changed = HuggingFaceWanI2VProvider(
        s,
        http_client=ok_http,
        gradio_client_factory=lambda _sp, _tok: FakeBrokenGradioClient(),
    )
    with pytest.raises(ProviderExecutionError) as err_api:
        api_changed.generate_image_to_video(
            VideoGenerationInput(
                original_prompt="Sunrise mist",
                normalized_prompt="Sunrise mist",
                source_image_path=str(src_img),
            )
        )
    assert "/generate_video" in str(err_api.value)

    # 3) Compatible endpoint WITHOUT end_image (wan2-2-fp8da-aoti-faster) vs WITH end_image
    captured_kwargs: list[dict] = []

    def make_client(with_end_image: bool):
        class FakeOkClient:
            def view_api(self, **_kw):
                params = [
                    {"parameter_name": "input_image"},
                    {"parameter_name": "prompt"},
                    {"parameter_name": "duration_seconds"},
                ]
                if with_end_image:
                    params.append({"parameter_name": "end_image"})
                return {"named_endpoints": {"/generate_video": {"parameters": params}}}

            def submit(self, **kwargs):
                captured_kwargs.append(kwargs)
                out_mp4 = tmp_path / f"out_{len(captured_kwargs)}.mp4"
                out_mp4.write_bytes(make_valid_mp4_bytes(4096))

                class FakeJob:
                    def done(self):
                        return True

                    def status(self):
                        return None

                    def result(self, timeout=15):
                        return ({"video": str(out_mp4)}, 42)

                return FakeJob()

        return FakeOkClient()

    fast_provider = HuggingFaceWanI2VProvider(
        s,
        http_client=ok_http,
        gradio_client_factory=lambda _sp, _tok: make_client(with_end_image=False),
    )
    res_fast = fast_provider.generate_image_to_video(
        VideoGenerationInput(
            original_prompt="Camera pans gently",
            normalized_prompt="Camera pans gently",
            source_image_path=str(src_img),
        )
    )
    assert res_fast.aspect_ratio == "9:16"
    assert (res_fast.width, res_fast.height) == (480, 832)
    assert "end_image" not in captured_kwargs[0]

    upsampler_provider = HuggingFaceWanI2VProvider(
        s,
        http_client=ok_http,
        gradio_client_factory=lambda _sp, _tok: make_client(with_end_image=True),
    )
    upsampler_provider.generate_image_to_video(
        VideoGenerationInput(
            original_prompt="Camera pans gently",
            normalized_prompt="Camera pans gently",
            source_image_path=str(src_img),
        )
    )
    assert captured_kwargs[1]["end_image"] is None


def test_i2v_validation_rights_and_fail_closed_safety(i2v_ctx) -> None:
    client, SessionLocal, fake_vision, fake_i2v, _ = i2v_ctx
    user_id = uuid.uuid4()
    token = _sync_user(client, user_id, "safety_i2v@example.com")
    img_bytes = make_pil_png(800, 600)

    # Capabilities endpoint reflects I2V specs & quote
    caps_res = client.get(
        "/api/v1/generations/video-i2v/capabilities",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert caps_res.status_code == 200
    assert caps_res.json()["credit_cost"] == 10
    assert caps_res.json()["supported_durations"] == [4]
    assert caps_res.json()["supported_resolutions"] == ["480p"]

    # Missing rights checkbox -> 422, 0 credits deducted
    no_rights = client.post(
        "/api/v1/generations/video-i2v",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "no-rights"},
        data={"prompt": "Gentle waves moving", "duration_seconds": "4", "resolution": "480p", "confirm_image_rights": "false"},
        files={"image": ("scene.png", img_bytes, "image/png")},
    )
    assert no_rights.status_code == 422

    # Vision unavailable / license error -> 503 fail-closed, 0 credits charged
    fake_vision.vision_mode = "license_error"
    lic_res = client.post(
        "/api/v1/generations/video-i2v",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "lic-err"},
        data={"prompt": "Gentle waves moving", "duration_seconds": "4", "resolution": "480p", "confirm_image_rights": "true"},
        files={"image": ("scene.png", img_bytes, "image/png")},
    )
    assert lic_res.status_code == 503

    # Unsafe image -> 400 blocked & CF neurons still counted
    fake_vision.vision_mode = "unsafe_image"
    unsafe_img = client.post(
        "/api/v1/generations/video-i2v",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "unsafe-img"},
        data={"prompt": "Make this move smoothly", "duration_seconds": "4", "resolution": "480p", "confirm_image_rights": "true"},
        files={"image": ("scene.png", img_bytes, "image/png")},
    )
    assert unsafe_img.status_code == 400

    # Misleading real person -> 400 blocked
    fake_vision.vision_mode = "real_person"
    fake_vision.real_person_decision = "BLOCK"
    real_person = client.post(
        "/api/v1/generations/video-i2v",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "real-person"},
        data={"prompt": "Make politician announce fake breaking news", "duration_seconds": "4", "resolution": "480p", "confirm_image_rights": "true"},
        files={"image": ("portrait.png", img_bytes, "image/png")},
    )
    assert real_person.status_code == 400

    # Unsafe negative prompt -> 400 blocked
    fake_vision.vision_mode = "safe"
    fake_vision.guard_verdict = "unsafe\nS1"
    unsafe_neg = client.post(
        "/api/v1/generations/video-i2v",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "unsafe-neg"},
        data={
            "prompt": "Gentle clouds floating",
            "negative_prompt": "explicit violence",
            "duration_seconds": "4",
            "resolution": "480p",
            "confirm_image_rights": "true",
        },
        files={"image": ("scene.png", img_bytes, "image/png")},
    )
    assert unsafe_neg.status_code == 400

    # Verify ZERO video credits were charged and ZERO HF provider calls happened, while CF safety neurons counted
    bal = client.get("/api/v1/credits/balance", headers={"Authorization": f"Bearer {token}"}).json()
    assert bal["video"]["balance"] == 20
    assert len(fake_i2v.i2v_calls) == 0
    with SessionLocal() as db:
        cf_used, _ = get_cf_neuron_usage(db)
        assert cf_used > 0


def test_i2v_multilingual_upload_idempotency_and_signed_download(i2v_ctx) -> None:
    client, _, _, fake_i2v, fake_storage = i2v_ctx
    user_a = uuid.uuid4()
    user_b = uuid.uuid4()
    token_a = _sync_user(client, user_a, "creator_a@example.com")
    token_b = _sync_user(client, user_b, "creator_b@example.com")
    portrait_bytes = make_pil_png(600, 900)

    # Hinglish prompt with rights confirmed + idempotency key
    resp1 = client.post(
        "/api/v1/generations/video-i2v",
        headers={"Authorization": f"Bearer {token_a}", "Idempotency-Key": "hinglish-i2v-1"},
        data={
            "prompt": "Nadi ki leharein dhire dhire chamakti hui chalein",
            "negative_prompt": "blurry",
            "duration_seconds": "4",
            "resolution": "480p",
            "confirm_image_rights": "true",
        },
        files={"image": ("river.png", portrait_bytes, "image/png")},
    )
    assert resp1.status_code == 202
    body1 = resp1.json()
    assert body1["replayed"] is False
    assert body1["remaining_balance"] == 10
    st1 = client.get(
        f"/api/v1/generations/{body1['job']['id']}/status",
        headers={"Authorization": f"Bearer {token_a}"},
    ).json()["job"]
    assert st1["job_type"] == "image_to_video"
    assert st1["status"] == "completed"
    assert st1["media"]["media_type"] == "video"
    assert st1["media"]["aspect_ratio"] == "9:16"
    assert st1["media"]["width"] == 480
    assert st1["media"]["height"] == 832
    assert len(fake_i2v.i2v_calls) == 1
    assert "waves" in fake_i2v.i2v_calls[0].normalized_prompt.lower()
    assert len(fake_storage.objects) == 1

    # Double-click idempotent replay returns same job without double charging
    resp2 = client.post(
        "/api/v1/generations/video-i2v",
        headers={"Authorization": f"Bearer {token_a}", "Idempotency-Key": "hinglish-i2v-1"},
        data={
            "prompt": "Nadi ki leharein dhire dhire chamakti hui chalein",
            "duration_seconds": "4",
            "resolution": "480p",
            "confirm_image_rights": "true",
        },
        files={"image": ("river.png", portrait_bytes, "image/png")},
    )
    assert resp2.status_code == 202
    assert resp2.json()["replayed"] is True
    assert resp2.json()["remaining_balance"] == 10
    assert len(fake_i2v.i2v_calls) == 1

    # Signed download allowed for owner, isolated for user_b
    media_id = st1["media"]["id"]
    dl_a = client.get(
        f"/api/v1/media/{media_id}/download",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert dl_a.status_code == 200
    assert dl_a.json()["mime_type"] == "video/mp4"

    dl_b = client.get(
        f"/api/v1/media/{media_id}/download",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert dl_b.status_code in (403, 404)


def test_i2v_failure_and_storage_failure_refund_once(i2v_ctx) -> None:
    client, SessionLocal, _, fake_i2v, fake_storage = i2v_ctx
    user_id = uuid.uuid4()
    token = _sync_user(client, user_id, "refund_i2v@example.com")
    img_bytes = make_pil_png(800, 600)

    # 1) Provider quota failure refunds exact 10 credits
    fake_i2v.fail_mode = "quota"
    r1 = client.post(
        "/api/v1/generations/video-i2v",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "fail-quota-1"},
        data={"prompt": "Trees swaying in breeze", "duration_seconds": "4", "resolution": "480p", "confirm_image_rights": "true"},
        files={"image": ("tree.png", img_bytes, "image/png")},
    )
    assert r1.status_code == 202
    j1 = client.get(
        f"/api/v1/generations/{r1.json()['job']['id']}/status",
        headers={"Authorization": f"Bearer {token}"},
    ).json()["job"]
    assert j1["status"] == "failed"
    assert j1["refunded"] is True
    assert QUOTA_EXCEEDED_MESSAGE in (j1["error_message"] or "")

    # 2) Storage failure refunds exact 10 credits
    fake_i2v.fail_mode = None
    fake_storage.fail_upload = True
    r2 = client.post(
        "/api/v1/generations/video-i2v",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "fail-storage-2"},
        data={"prompt": "Ocean waves rolling", "duration_seconds": "4", "resolution": "480p", "confirm_image_rights": "true"},
        files={"image": ("sea.png", img_bytes, "image/png")},
    )
    assert r2.status_code == 202
    j2 = client.get(
        f"/api/v1/generations/{r2.json()['job']['id']}/status",
        headers={"Authorization": f"Bearer {token}"},
    ).json()["job"]
    assert j2["status"] == "failed"
    assert j2["refunded"] is True

    bal = client.get("/api/v1/credits/balance", headers={"Authorization": f"Bearer {token}"}).json()
    assert bal["video"]["balance"] == 20

    with SessionLocal() as db:
        refund_rows = list(
            db.scalars(
                select(CreditLedger).where(
                    CreditLedger.user_id == user_id,
                    CreditLedger.entry_type == "refund",
                )
            )
        )
        assert len(refund_rows) == 2
        assert all(row.amount_delta == 10 for row in refund_rows)


def test_i2v_daily_gpu_seconds_limit_and_shared_worker_lock(i2v_ctx) -> None:
    client, SessionLocal, _, fake_i2v, _ = i2v_ctx
    user_id = uuid.uuid4()
    token = _sync_user(client, user_id, "limit_i2v@example.com")
    img_bytes = make_pil_png(800, 600)

    # Lower daily_hf_gpu_seconds_limit to 60s so 1 I2V (60s) exhausts budget
    with SessionLocal() as db:
        row = db.scalar(
            select(SystemSetting).where(SystemSetting.setting_key == "daily_hf_gpu_seconds_limit")
        )
        assert row is not None
        row.value_json = {"limit": 60}
        db.commit()

    # 1st I2V succeeds and consumes 60s actual GPU time
    first = client.post(
        "/api/v1/generations/video-i2v",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "gpu-cap-1"},
        data={"prompt": "Mist drifting over lake", "duration_seconds": "4", "resolution": "480p", "confirm_image_rights": "true"},
        files={"image": ("lake.png", img_bytes, "image/png")},
    )
    assert first.status_code == 202
    st_first = client.get(
        f"/api/v1/generations/{first.json()['job']['id']}/status",
        headers={"Authorization": f"Bearer {token}"},
    ).json()["job"]
    assert st_first["status"] == "completed"

    with SessionLocal() as db:
        used_secs, breakdown = get_hf_gpu_seconds_usage(db)
        assert used_secs == 60
        assert breakdown.get("image_to_video") == 60

    # 2nd I2V is blocked 429 BEFORE charging credits
    second = client.post(
        "/api/v1/generations/video-i2v",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "gpu-cap-2"},
        data={"prompt": "Another lake video", "duration_seconds": "4", "resolution": "480p", "confirm_image_rights": "true"},
        files={"image": ("lake2.png", img_bytes, "image/png")},
    )
    assert second.status_code == 429
    assert second.json()["detail"] == QUOTA_EXCEEDED_MESSAGE
    assert len(fake_i2v.i2v_calls) == 1

    # Verify shared lock enforces max_active_seen == 1 across concurrent T2V + I2V workers
    with SessionLocal() as db:
        w = db.scalar(
            select(CreditWallet).where(
                CreditWallet.user_id == user_id, CreditWallet.wallet_type == "video"
            )
        )
        assert w is not None
        assert w.balance == 10
        row = db.scalar(
            select(SystemSetting).where(SystemSetting.setting_key == "daily_hf_gpu_seconds_limit")
        )
        assert row is not None
        row.value_json = {"limit": 500}
        db.commit()

        job_t2v = GenerationJob(
            user_id=user_id,
            job_type="text_to_video",
            status="waiting_in_queue",
            original_prompt="Slow sunset",
            normalized_prompt="Slow sunset",
            settings_json={"duration_seconds": 4, "resolution": "480p", "aspect_ratio": "16:9"},
            credit_cost=10,
            refunded=False,
        )
        job_i2v = GenerationJob(
            user_id=user_id,
            job_type="image_to_video",
            status="waiting_in_queue",
            original_prompt="Gentle wind",
            normalized_prompt="Gentle wind",
            settings_json={"duration_seconds": 4, "resolution": "480p", "aspect_ratio": "16:9"},
            credit_cost=10,
            refunded=False,
        )
        db.add_all([job_t2v, job_i2v])
        db.commit()
        t2v_id, i2v_id = job_t2v.id, job_i2v.id

    fake_i2v.delay_seconds = 0.25
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(
            process_video_generation_job,
            t2v_id,
            session_factory=SessionLocal,
            video_provider=fake_i2v,
            storage_service=InMemoryStorageService(),
        )
        f2 = pool.submit(
            process_video_i2v_generation_job,
            i2v_id,
            session_factory=SessionLocal,
            video_i2v_provider=fake_i2v,
            storage_service=InMemoryStorageService(),
            source_image_bytes=img_bytes,
        )
        f1.result()
        f2.result()

    assert fake_i2v.max_active_seen == 1
