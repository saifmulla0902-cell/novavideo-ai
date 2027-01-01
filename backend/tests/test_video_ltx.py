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
)
from app.providers.huggingface import (
    LTX_RESOLUTION_DIMENSIONS,
    HuggingFaceLTXVideoProvider,
    HuggingFaceWanI2VProvider,
    HuggingFaceWanVideoProvider,
    estimate_ltx_gpu_seconds,
)
from app.services.credit_service import (
    QUOTA_EXCEEDED_MESSAGE,
    get_hf_gpu_seconds_usage,
    seed_default_settings,
)
from app.services.generation_service import (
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


def make_pil_png(
    width: int = 900,
    height: int = 600,
    color: tuple[int, int, int] = (45, 130, 210),
) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def make_valid_mp4_bytes(size: int = 4096) -> bytes:
    header = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom"
    return header + b"\x00" * max(0, size - len(header))


class FakeCloudflareAssistant(ImageProvider):
    def __init__(self) -> None:
        self.configured = True
        self.vision_configured = True
        self.vision_mode = "safe"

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
            return "ALLOW"
        content = messages[-1]["content"]
        return f'{{"detected_language": "en", "normalized_prompt": "{content}"}}'

    def run_moderation_check(self, prompt_text: str) -> str:
        return "safe"

    def inspect_image_safety(
        self, image_bytes: bytes, *, mime_type: str = "image/png"
    ) -> VisionSafetyResult:
        if self.vision_mode == "unsafe":
            return VisionSafetyResult(
                is_safe=False,
                contains_real_person=False,
                is_minor=False,
                summary="Unsafe visual",
                reason="Explicit or restricted imagery",
            )
        return VisionSafetyResult(
            is_safe=True,
            contains_real_person=False,
            is_minor=False,
            summary="Clean coastal cliff landscape",
            reason=None,
        )


class SharedConcurrencyTracker:
    def __init__(self) -> None:
        self._guard = threading.Lock()
        self.active_now = 0
        self.max_active_seen = 0

    def enter(self) -> None:
        with self._guard:
            self.active_now += 1
            self.max_active_seen = max(self.max_active_seen, self.active_now)

    def leave(self) -> None:
        with self._guard:
            self.active_now -= 1


class FakeWanT2VProvider(VideoProvider):
    def __init__(self, tracker: SharedConcurrencyTracker) -> None:
        self.configured = True
        self.gpu_seconds_per_call = 45
        self.delay_seconds = 0.0
        self.calls: list[VideoGenerationInput] = []
        self._tracker = tracker

    @property
    def provider_name(self) -> str:
        return "huggingface_zerogpu"

    @property
    def model_id(self) -> str:
        return "Upsampler/wan-2-2-14b-text-to-video"

    def is_configured(self) -> bool:
        return self.configured

    def capabilities(self) -> VideoCapabilities:
        return VideoCapabilities(
            provider_name=self.provider_name,
            model_id=self.model_id,
            supported_durations=(3, 4),
            supported_resolutions=("480p",),
            supported_aspect_ratios=("16:9", "9:16", "1:1", "4:3", "3:4"),
            supports_image_to_video=False,
            supports_negative_prompt=True,
            max_prompt_length=1500,
            estimated_gpu_seconds=40,
        )

    def generate_video(
        self,
        request: VideoGenerationInput,
        *,
        on_status: Callable[[str], None] | None = None,
    ) -> VideoGenerationOutput:
        self._tracker.enter()
        try:
            self.calls.append(request)
            if self.delay_seconds > 0:
                time.sleep(self.delay_seconds)
            dim_map = {
                "16:9": (832, 480),
                "9:16": (480, 832),
                "1:1": (640, 640),
                "4:3": (768, 576),
                "3:4": (576, 768),
            }
            w, h = dim_map[request.aspect_ratio]
            return VideoGenerationOutput(
                video_bytes=make_valid_mp4_bytes(),
                mime_type="video/mp4",
                file_extension="mp4",
                width=w,
                height=h,
                duration_seconds=float(request.duration_seconds),
                aspect_ratio=request.aspect_ratio,
                provider_name=self.provider_name,
                model_name=self.model_id,
                gpu_seconds_used=self.gpu_seconds_per_call,
            )
        finally:
            self._tracker.leave()


class FakeLTXProvider(VideoProvider):
    def __init__(self, tracker: SharedConcurrencyTracker) -> None:
        self.configured = True
        self.fail_mode: str | None = None  # quota | down | None
        self.gpu_seconds_per_call = 58
        self.delay_seconds = 0.0
        self.t2v_calls: list[VideoGenerationInput] = []
        self.i2v_calls: list[VideoGenerationInput] = []
        self._tracker = tracker

    @property
    def provider_name(self) -> str:
        return "huggingface_zerogpu"

    @property
    def model_id(self) -> str:
        return "Lightricks/LTX-2-3"

    def is_configured(self) -> bool:
        return self.configured

    def capabilities(self) -> VideoCapabilities:
        return VideoCapabilities(
            provider_name=self.provider_name,
            model_id=self.model_id,
            supported_durations=(2, 3, 4),
            supported_resolutions=("512p", "720p", "1024p_upscaled"),
            supported_aspect_ratios=("16:9", "9:16", "1:1", "4:3", "3:4", "3:2", "2:3"),
            supports_image_to_video=True,
            supports_negative_prompt=False,
            max_prompt_length=1500,
            estimated_gpu_seconds=60,
            default_steps=4,
            max_steps=4,
            default_guidance_scale=1.0,
            default_guidance_scale_2=1.0,
            supports_audio=True,
            supports_steps=False,
            supports_guidance=False,
            aspect_ratios_by_resolution={
                res: tuple(ratios.keys())
                for res, ratios in LTX_RESOLUTION_DIMENSIONS.items()
            },
        )

    def i2v_capabilities(self) -> VideoCapabilities:
        return self.capabilities()

    def _produce(
        self,
        request: VideoGenerationInput,
        *,
        is_i2v: bool,
        on_status: Callable[[str], None] | None = None,
    ) -> VideoGenerationOutput:
        self._tracker.enter()
        try:
            if is_i2v:
                self.i2v_calls.append(request)
            else:
                self.t2v_calls.append(request)
            if self.delay_seconds > 0:
                time.sleep(self.delay_seconds)
            if on_status is not None:
                on_status("generating")
            if self.fail_mode == "quota":
                raise ProviderQuotaError(QUOTA_EXCEEDED_MESSAGE)
            if self.fail_mode == "down":
                raise ProviderExecutionError("Video Space 'Lightricks/LTX-2-3' error: runtime failure")
            res_key = "512p" if request.resolution == "480p" else request.resolution
            ratio = (
                "3:2"
                if (is_i2v and (not request.aspect_ratio or request.aspect_ratio == "auto"))
                else request.aspect_ratio
            )
            w, h = LTX_RESOLUTION_DIMENSIONS[res_key][ratio]
            return VideoGenerationOutput(
                video_bytes=make_valid_mp4_bytes(6144),
                mime_type="video/mp4",
                file_extension="mp4",
                width=w,
                height=h,
                duration_seconds=float(request.duration_seconds),
                aspect_ratio=ratio,
                provider_name=self.provider_name,
                model_name=self.model_id,
                gpu_seconds_used=self.gpu_seconds_per_call,
            )
        finally:
            self._tracker.leave()

    def generate_video(
        self,
        request: VideoGenerationInput,
        *,
        on_status: Callable[[str], None] | None = None,
    ) -> VideoGenerationOutput:
        return self._produce(request, is_i2v=False, on_status=on_status)

    def generate_image_to_video(
        self,
        request: VideoGenerationInput,
        *,
        on_status: Callable[[str], None] | None = None,
    ) -> VideoGenerationOutput:
        return self._produce(request, is_i2v=True, on_status=on_status)


class InMemoryStorage(StorageService):
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    @property
    def bucket_name(self) -> str:
        return "novavideo-private"

    def is_configured(self) -> bool:
        return True

    def upload_bytes(self, object_path: str, data: bytes, content_type: str) -> str:
        self.objects[object_path] = data
        return object_path

    def create_signed_url(
        self,
        object_path: str,
        *,
        expires_in: int = 3600,
        download_filename: str | None = None,
    ) -> tuple[str, datetime]:
        return f"https://signed.local/{object_path}", datetime.now(timezone.utc) + timedelta(
            seconds=expires_in
        )

    def delete_object(self, object_path: str) -> None:
        self.objects.pop(object_path, None)


@pytest.fixture()
def ltx_ctx(tmp_path):
    db_file = tmp_path / "test_ltx.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def _configure_sqlite(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    with SessionLocal() as db:
        seed_default_settings(db)

    tracker = SharedConcurrencyTracker()
    fake_cf = FakeCloudflareAssistant()
    fake_wan = FakeWanT2VProvider(tracker)
    fake_ltx = FakeLTXProvider(tracker)
    fake_storage = InMemoryStorage()

    test_settings = Settings(
        _env_file=None,
        DATABASE_URL=f"sqlite:///{db_file}",
        SUPABASE_URL=TEST_SUPABASE_URL,
        SUPABASE_PUBLISHABLE_KEY="sb_publishable_test",
        SUPABASE_SECRET_KEY="sb_secret_test",
        SUPABASE_JWT_SECRET=TEST_JWT_SECRET,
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
    app.dependency_overrides[get_image_provider] = lambda: fake_cf
    app.dependency_overrides[get_prompt_assistant] = lambda: fake_cf
    app.dependency_overrides[get_video_provider] = lambda: fake_wan
    app.dependency_overrides[get_video_i2v_provider] = lambda: fake_wan
    app.dependency_overrides[get_ltx_video_provider] = lambda: fake_ltx
    app.dependency_overrides[get_storage_service] = lambda: fake_storage

    with TestClient(app) as client:
        yield client, SessionLocal, fake_cf, fake_wan, fake_ltx, fake_storage, tracker

    app.dependency_overrides.clear()
    engine.dispose()


def _sync_user(client: TestClient, email: str) -> tuple[uuid.UUID, str]:
    uid = uuid.uuid4()
    token = make_test_jwt(uid, email)
    r = client.post("/api/v1/auth/sync", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    return uid, token


def test_wan_4_3_and_3_4_ratios_and_huggingface_provider_contract(tmp_path) -> None:
    settings = Settings(
        _env_file=None,
        HF_TOKEN="hf_secret_12345",
        HF_VIDEO_SPACE="Upsampler/wan-2-2-14b-text-to-video",
    )
    running_http = httpx.Client(
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(200, json={"runtime": {"stage": "RUNNING"}})
        )
    )
    out_file = tmp_path / "wan43.mp4"
    out_file.write_bytes(make_valid_mp4_bytes())
    submitted_calls: list[dict] = []

    class MockStatus:
        code = type("Code", (), {"name": "PROCESSING"})()

    class MockGradioJob:
        def __init__(self, fpath: str):
            self._fpath = fpath
            self._done = False

        def done(self):
            res = self._done
            self._done = True
            return res

        def status(self):
            return MockStatus()

        def result(self, timeout=15):
            return ({"video": self._fpath}, 42)

    class MockWanClient:
        def view_api(self, **_kw):
            return {
                "named_endpoints": {
                    "/generate_video": {
                        "parameters": [
                            {"parameter_name": "prompt"},
                            {
                                "parameter_name": "aspect_ratio",
                                "type": {
                                    "enum": [
                                        "16:9 (832x480)",
                                        "9:16 (480x832)",
                                        "1:1 (640x640)",
                                        "4:3 (768x576)",
                                        "3:4 (576x768)",
                                    ]
                                },
                            },
                            {"parameter_name": "duration_seconds"},
                        ]
                    }
                }
            }

        def submit(self, **kw):
            submitted_calls.append(kw)
            out_file.write_bytes(make_valid_mp4_bytes())
            return MockGradioJob(str(out_file))

    provider = HuggingFaceWanVideoProvider(
        settings,
        http_client=running_http,
        gradio_client_factory=lambda _s, _t: MockWanClient(),
    )
    assert provider.capabilities().supported_aspect_ratios == ("16:9", "9:16", "1:1", "4:3", "3:4")

    res43 = provider.generate_video(
        VideoGenerationInput(
            original_prompt="Mountain stream",
            normalized_prompt="Mountain stream",
            aspect_ratio="4:3",
        )
    )
    assert (res43.width, res43.height) == (768, 576)
    assert submitted_calls[-1]["aspect_ratio"] == "4:3 (768x576)"

    res34 = provider.generate_video(
        VideoGenerationInput(
            original_prompt="Waterfall cliff",
            normalized_prompt="Waterfall cliff",
            aspect_ratio="3:4",
        )
    )
    assert (res34.width, res34.height) == (576, 768)
    assert submitted_calls[-1]["aspect_ratio"] == "3:4 (576x768)"


def test_huggingface_ltx_provider_contract_dims_audio_and_errors(tmp_path) -> None:
    # 1. Verify all LTX dimensions are strictly /64 aligned and 1024p_upscaled is restricted
    for res_key, ratio_map in LTX_RESOLUTION_DIMENSIONS.items():
        for ratio, (w, h) in ratio_map.items():
            assert w % 64 == 0 and h % 64 == 0, f"{res_key} {ratio} ({w}x{h}) not /64"
    assert set(LTX_RESOLUTION_DIMENSIONS["1024p_upscaled"].keys()) == {"1:1", "3:2", "2:3"}

    # 2. Space ID comes dynamically from Settings (.env)
    custom_settings = Settings(
        _env_file=None,
        HF_TOKEN="hf_secret_abc",
        HF_LTX_VIDEO_SPACE="custom-org/custom-ltx-space",
    )
    custom_provider = HuggingFaceLTXVideoProvider(custom_settings)
    assert custom_provider.model_id == "custom-org/custom-ltx-space"

    running_http = httpx.Client(
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(200, json={"runtime": {"stage": "RUNNING"}})
        )
    )
    submitted: list[dict] = []
    out_mp4 = tmp_path / "ltx.mp4"
    src_img = tmp_path / "src23.png"
    src_img.write_bytes(make_pil_png(1024, 1536))

    class MockGradioJob:
        def __init__(self, fpath: str):
            self._fpath = fpath

        def done(self):
            return True

        def result(self, timeout=15):
            return ({"video": self._fpath}, 42)

    class MockLTXClient:
        def view_api(self, **_kw):
            return {
                "named_endpoints": {
                    "/generate_video": {
                        "parameters": [
                            {"parameter_name": "input_image"},
                            {"parameter_name": "prompt"},
                            {"parameter_name": "duration"},
                            {"parameter_name": "enhance_prompt"},
                            {"parameter_name": "seed"},
                            {"parameter_name": "randomize_seed"},
                            {"parameter_name": "height"},
                            {"parameter_name": "width"},
                        ]
                    }
                }
            }

        def submit(self, **kw):
            submitted.append(kw)
            out_mp4.write_bytes(make_valid_mp4_bytes())
            return MockGradioJob(str(out_mp4))

    provider = HuggingFaceLTXVideoProvider(
        Settings(_env_file=None, HF_TOKEN="hf_secret_abc", HF_LTX_VIDEO_SPACE="Lightricks/LTX-2-3"),
        http_client=running_http,
        gradio_client_factory=lambda _s, _t: MockLTXClient(),
    )

    # T2V 720p 16:9
    t2v_out = provider.generate_video(
        VideoGenerationInput(
            original_prompt="Neon rain",
            normalized_prompt="Neon rain street tracking shot",
            duration_seconds=4,
            resolution="720p",
            aspect_ratio="16:9",
            include_audio=True,
        )
    )
    assert (t2v_out.width, t2v_out.height) == (1280, 704)
    assert submitted[-1]["input_image"] is None
    assert submitted[-1]["enhance_prompt"] is False
    assert (submitted[-1]["width"], submitted[-1]["height"]) == (1280, 704)

    # I2V 1024p_upscaled with auto aspect from 1024x1536 image -> snaps 2:3 -> (1024, 1536)
    i2v_out = provider.generate_image_to_video(
        VideoGenerationInput(
            original_prompt="Hair blowing in wind",
            normalized_prompt="Hair blowing gently in the wind",
            duration_seconds=4,
            resolution="1024p_upscaled",
            aspect_ratio="auto",
            source_image_path=str(src_img),
            include_audio=True,
        )
    )
    assert (i2v_out.width, i2v_out.height) == (1024, 1536)
    assert i2v_out.aspect_ratio == "2:3"
    assert submitted[-1]["input_image"] is not None

    # Unsupported 1024p_upscaled + 16:9 rejected before Space call
    with pytest.raises(ProviderExecutionError, match="1:1, 3:2, and 2:3"):
        provider.generate_video(
            VideoGenerationInput(
                original_prompt="Ocean",
                normalized_prompt="Ocean",
                duration_seconds=4,
                resolution="1024p_upscaled",
                aspect_ratio="16:9",
            )
        )

    # Unsupported 6s rejected cleanly
    with pytest.raises(ProviderExecutionError, match="durations"):
        provider.generate_video(
            VideoGenerationInput(
                original_prompt="Ocean",
                normalized_prompt="Ocean",
                duration_seconds=6,
                resolution="720p",
                aspect_ratio="16:9",
            )
        )

    # Space API change (missing width parameter) raises clear ProviderExecutionError
    class BrokenLTXClient(MockLTXClient):
        def view_api(self, **_kw):
            return {"named_endpoints": {"/generate_video": {"parameters": [{"parameter_name": "prompt"}]}}}

    broken_provider = HuggingFaceLTXVideoProvider(
        Settings(_env_file=None, HF_TOKEN="hf_secret_abc", HF_LTX_VIDEO_SPACE="Lightricks/LTX-2-3"),
        http_client=running_http,
        gradio_client_factory=lambda _s, _t: BrokenLTXClient(),
    )
    with pytest.raises(ProviderExecutionError, match="requires API alignment"):
        broken_provider.generate_video(
            VideoGenerationInput(
                original_prompt="Ocean",
                normalized_prompt="Ocean",
                duration_seconds=4,
                resolution="720p",
                aspect_ratio="16:9",
            )
        )


def test_ltx_capabilities_pricing_quotes_and_hidden_upscale_enforcement(ltx_ctx) -> None:
    client, _, _, _, _, _, _ = ltx_ctx
    _, token = _sync_user(client, "ltxcaps@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    caps_res = client.get("/api/v1/generations/video/capabilities", headers=headers)
    assert caps_res.status_code == 200
    data = caps_res.json()
    assert data["supported_aspect_ratios"] == ["16:9", "9:16", "1:1", "4:3", "3:4"]
    ltx = data["ltx"]
    assert ltx is not None
    assert ltx["model_id"] == "Lightricks/LTX-2-3"
    assert ltx["supported_durations"] == [2, 3, 4]
    assert ltx["supported_resolutions"] == ["512p", "720p", "1024p_upscaled"]
    assert ltx["resolution_labels"]["1024p_upscaled"] == "1024p (Upscaled · Audio)"
    assert ltx["aspect_ratios_by_resolution"]["1024p_upscaled"] == ["1:1", "3:2", "2:3"]
    assert ltx["credit_cost_by_resolution"] == {
        "512p": 15,
        "720p": 20,
        "1024p_upscaled": 20,
    }
    assert ltx["credit_costs_by_duration"] == {
        "2": {"512p": 8, "720p": 12, "1024p_upscaled": 14},
        "3": {"512p": 12, "720p": 16, "1024p_upscaled": 18},
        "4": {"512p": 15, "720p": 20, "1024p_upscaled": 20},
    }
    assert ltx["supports_audio"] is True

    # Pricing quotes
    q_512 = client.post(
        "/api/v1/generations/quote",
        headers=headers,
        json={"media_type": "video", "engine": "ltx", "duration_seconds": 4, "resolution": "512p"},
    )
    assert q_512.status_code == 200
    assert q_512.json()["credit_cost"] == 15
    assert q_512.json()["pricing_key"] == "video_4s_512p_audio"

    q_720 = client.post(
        "/api/v1/generations/quote",
        headers=headers,
        json={"media_type": "video", "engine": "ltx", "duration_seconds": 4, "resolution": "720p"},
    )
    assert q_720.status_code == 200
    assert q_720.json()["credit_cost"] == 20

    q_up_ok = client.post(
        "/api/v1/generations/quote",
        headers=headers,
        json={
            "media_type": "video",
            "engine": "ltx",
            "duration_seconds": 4,
            "resolution": "1024p_upscaled",
            "aspect_ratio": "3:2",
        },
    )
    assert q_up_ok.status_code == 200
    assert q_up_ok.json()["credit_cost"] == 20

    # Unsupported 1024p_upscaled + 16:9 rejected at quote & generation without charging
    q_up_bad = client.post(
        "/api/v1/generations/quote",
        headers=headers,
        json={
            "media_type": "video",
            "engine": "ltx",
            "duration_seconds": 4,
            "resolution": "1024p_upscaled",
            "aspect_ratio": "16:9",
        },
    )
    assert q_up_bad.status_code == 422

    r_bad = client.post(
        "/api/v1/generations/video",
        headers={**headers, "Idempotency-Key": "ltx-bad-upscale-169"},
        json={
            "prompt": "Waves crashing at sunset",
            "engine": "ltx",
            "duration_seconds": 4,
            "resolution": "1024p_upscaled",
            "aspect_ratio": "16:9",
        },
    )
    assert r_bad.status_code == 422

    r_bad_6s = client.post(
        "/api/v1/generations/video",
        headers={**headers, "Idempotency-Key": "ltx-bad-6s"},
        json={
            "prompt": "Waves crashing at sunset",
            "engine": "ltx",
            "duration_seconds": 6,
            "resolution": "720p",
            "aspect_ratio": "16:9",
        },
    )
    assert r_bad_6s.status_code == 422

    bal = client.get("/api/v1/credits/balance", headers=headers)
    assert bal.json()["video"]["balance"] == 20


def test_ltx_t2v_i2v_single_refund_and_shared_gpu_budget(ltx_ctx) -> None:
    client, SessionLocal, fake_cf, fake_wan, fake_ltx, fake_storage, tracker = ltx_ctx

    # User 1: LTX T2V 720p succeeds (20 credits) & saves 1280x704 w/ audio metadata
    uid1, tok1 = _sync_user(client, "ltxuser1@example.com")
    r_t2v = client.post(
        "/api/v1/generations/video",
        headers={"Authorization": f"Bearer {tok1}", "Idempotency-Key": "ltx-t2v-720"},
        json={
            "prompt": "Camera pans across rainy neon Tokyo alley with footsteps",
            "engine": "ltx",
            "duration_seconds": 4,
            "resolution": "720p",
            "aspect_ratio": "16:9",
        },
    )
    assert r_t2v.status_code == 202
    job_t2v = r_t2v.json()["job"]
    status_t2v = client.get(
        f"/api/v1/generations/{job_t2v['id']}/status",
        headers={"Authorization": f"Bearer {tok1}"},
    ).json()["job"]
    assert status_t2v["status"] == "completed"
    assert status_t2v["credit_cost"] == 20
    assert status_t2v["settings_json"]["engine"] == "ltx"
    assert status_t2v["settings_json"]["supports_audio"] is True
    assert status_t2v["media"]["width"] == 1280
    assert status_t2v["media"]["height"] == 704
    assert status_t2v["media"]["storage_path"] in fake_storage.objects

    # User 2: LTX I2V fail-closed unsafe image blocks without charging; 1024p_upscaled 3:2 succeeds
    uid2, tok2 = _sync_user(client, "ltxuser2@example.com")
    fake_cf.vision_mode = "unsafe"
    r_unsafe = client.post(
        "/api/v1/generations/video-i2v",
        headers={"Authorization": f"Bearer {tok2}", "Idempotency-Key": "ltx-i2v-unsafe"},
        files={"image": ("scene.png", make_pil_png(900, 600), "image/png")},
        data={
            "prompt": "Ocean waves rolling",
            "engine": "ltx",
            "duration_seconds": 4,
            "resolution": "512p",
            "aspect_ratio": "3:2",
            "confirm_image_rights": "true",
        },
    )
    assert r_unsafe.status_code == 400
    assert client.get("/api/v1/credits/balance", headers={"Authorization": f"Bearer {tok2}"}).json()["video"]["balance"] == 20

    fake_cf.vision_mode = "safe"
    r_i2v_up = client.post(
        "/api/v1/generations/video-i2v",
        headers={"Authorization": f"Bearer {tok2}", "Idempotency-Key": "ltx-i2v-1024"},
        files={"image": ("scene32.png", make_pil_png(900, 600), "image/png")},
        data={
            "prompt": "Wind blowing across coastal cliffs with waves roaring",
            "engine": "ltx",
            "duration_seconds": 4,
            "resolution": "1024p_upscaled",
            "aspect_ratio": "auto",
            "confirm_image_rights": "true",
        },
    )
    assert r_i2v_up.status_code == 202
    job_i2v = client.get(
        f"/api/v1/generations/{r_i2v_up.json()['job']['id']}/status",
        headers={"Authorization": f"Bearer {tok2}"},
    ).json()["job"]
    assert job_i2v["status"] == "completed"
    assert job_i2v["media"]["width"] == 1536
    assert job_i2v["media"]["height"] == 1024
    assert job_i2v["media"]["aspect_ratio"] == "3:2"

    # User 3: Space down refunds exact 15 credits once and never twice
    uid3, tok3 = _sync_user(client, "ltxuser3@example.com")
    fake_ltx.fail_mode = "down"
    r_fail = client.post(
        "/api/v1/generations/video",
        headers={"Authorization": f"Bearer {tok3}", "Idempotency-Key": "ltx-fail-refund"},
        json={
            "prompt": "Failing test job on space down",
            "engine": "ltx",
            "duration_seconds": 4,
            "resolution": "512p",
            "aspect_ratio": "4:3",
        },
    )
    assert r_fail.status_code == 202
    failed_job = client.get(
        f"/api/v1/generations/{r_fail.json()['job']['id']}/status",
        headers={"Authorization": f"Bearer {tok3}"},
    ).json()["job"]
    assert failed_job["status"] == "failed"
    assert failed_job["refunded"] is True
    assert client.get("/api/v1/credits/balance", headers={"Authorization": f"Bearer {tok3}"}).json()["video"]["balance"] == 20
    with SessionLocal() as db:
        refund_entries = list(
            db.scalars(
                select(CreditLedger).where(
                    CreditLedger.user_id == uid3,
                    CreditLedger.entry_type == "refund",
                )
            )
        )
        assert len(refund_entries) == 1
        assert refund_entries[0].amount_delta == 15

    # Shared GPU budget across Wan + LTX: lower cap to 150s (already ~116s spent above -> Wan 45s passes or LTX 60s blocked)
    fake_ltx.fail_mode = None
    with SessionLocal() as db:
        used_so_far, _ = get_hf_gpu_seconds_usage(db)
        assert used_so_far == 58 * 2  # both LTX completed jobs logged 58s each = 116s
        row = db.scalar(
            select(SystemSetting).where(SystemSetting.setting_key == "daily_hf_gpu_seconds_limit")
        )
        assert row is not None
        row.value_json = {"limit": used_so_far + 45}  # room for Wan (40s est / 45s actual) but NOT LTX 720p (60s est)
        db.commit()

    # LTX 720p (needs 60s > 45s remaining) is blocked BEFORE charging credits
    _, tok4 = _sync_user(client, "ltxuser4@example.com")
    r_blocked_gpu = client.post(
        "/api/v1/generations/video",
        headers={"Authorization": f"Bearer {tok4}", "Idempotency-Key": "ltx-gpu-limit"},
        json={
            "prompt": "Blocked by shared GPU budget",
            "engine": "ltx",
            "duration_seconds": 4,
            "resolution": "720p",
            "aspect_ratio": "16:9",
        },
    )
    assert r_blocked_gpu.status_code == 429
    assert r_blocked_gpu.json()["detail"] == QUOTA_EXCEEDED_MESSAGE
    assert client.get("/api/v1/credits/balance", headers={"Authorization": f"Bearer {tok4}"}).json()["video"]["balance"] == 20

    # Wan 2.2 4s 4:3 (needs 40s <= 45s remaining) uses the same shared pool and pushes total to 161s!
    r_wan_43 = client.post(
        "/api/v1/generations/video",
        headers={"Authorization": f"Bearer {tok4}", "Idempotency-Key": "wan-43-shared-pool"},
        json={
            "prompt": "Slow pan across misty valley",
            "engine": "wan",
            "duration_seconds": 4,
            "resolution": "480p",
            "aspect_ratio": "4:3",
        },
    )
    assert r_wan_43.status_code == 202
    wan_done = client.get(
        f"/api/v1/generations/{r_wan_43.json()['job']['id']}/status",
        headers={"Authorization": f"Bearer {tok4}"},
    ).json()["job"]
    assert wan_done["media"]["width"] == 768
    assert wan_done["media"]["height"] == 576
    with SessionLocal() as db:
        total_after, bd = get_hf_gpu_seconds_usage(db)
        assert total_after == 116 + 45
        assert "text_to_video" in bd


def test_shared_video_lock_serializes_wan_and_ltx_requests(ltx_ctx) -> None:
    client, SessionLocal, _, fake_wan, fake_ltx, _, tracker = ltx_ctx
    with SessionLocal() as db:
        row = db.scalar(
            select(SystemSetting).where(SystemSetting.setting_key == "daily_video_generation_limit")
        )
        assert row is not None
        row.value_json = {"limit": 10}
        db.commit()

    fake_wan.delay_seconds = 0.08
    fake_ltx.delay_seconds = 0.08
    _, tok_a = _sync_user(client, "locka@example.com")
    _, tok_b = _sync_user(client, "lockb@example.com")

    def fire_wan():
        return client.post(
            "/api/v1/generations/video",
            headers={"Authorization": f"Bearer {tok_a}", "Idempotency-Key": f"wan-{uuid.uuid4()}"},
            json={
                "prompt": "Wan concurrency clip",
                "engine": "wan",
                "duration_seconds": 4,
                "resolution": "480p",
                "aspect_ratio": "4:3",
            },
        )

    def fire_ltx():
        return client.post(
            "/api/v1/generations/video",
            headers={"Authorization": f"Bearer {tok_b}", "Idempotency-Key": f"ltx-{uuid.uuid4()}"},
            json={
                "prompt": "LTX concurrency clip",
                "engine": "ltx",
                "duration_seconds": 4,
                "resolution": "512p",
                "aspect_ratio": "3:2",
            },
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(fire_wan)
        f2 = pool.submit(fire_ltx)
        assert f1.result().status_code == 202
        assert f2.result().status_code == 202

    assert tracker.max_active_seen == 1


def test_fast_short_durations_upsampler_ltx_default_and_wan_cfg1(ltx_ctx) -> None:
    # 1. Default LTX Space points to Upsampler/ltx-video and estimators match 24 fps formula
    default_settings = Settings(_env_file=None, HF_TOKEN="hf_test")
    assert default_settings.HF_LTX_VIDEO_SPACE == "Upsampler/ltx-video"
    assert estimate_ltx_gpu_seconds(2, "512p", "1:1") == 22
    assert estimate_ltx_gpu_seconds(2, "512p", "16:9") == 27
    assert estimate_ltx_gpu_seconds(3, "512p", "16:9") == 33
    assert estimate_ltx_gpu_seconds(4, "512p", "16:9") == 39
    assert estimate_ltx_gpu_seconds(4, "720p", "16:9") == 63
    assert estimate_ltx_gpu_seconds(4, "1024p_upscaled", "3:2") == 98

    wan_caps = HuggingFaceWanVideoProvider(default_settings).capabilities()
    wan_i2v_caps = HuggingFaceWanI2VProvider(default_settings).i2v_capabilities()
    ltx_caps = HuggingFaceLTXVideoProvider(default_settings).capabilities()
    assert wan_caps.supported_durations == (3, 4)
    assert wan_caps.default_guidance_scale_2 == 1.0
    assert wan_i2v_caps.supported_durations == (3, 4)
    assert wan_i2v_caps.default_guidance_scale_2 == 1.0
    assert ltx_caps.supported_durations == (2, 3, 4)

    # 2. End-to-end 2s (8 cr) & 3s (12 cr / 8 cr) T2V + I2V flow + quotes
    client, _, _, fake_wan, fake_ltx, _, _ = ltx_ctx
    _, token = _sync_user(client, "fastclips@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    r_ltx_2s = client.post(
        "/api/v1/generations/video",
        headers={**headers, "Idempotency-Key": "ltx-fast-2s"},
        json={
            "prompt": "Raindrops rippling across a quiet puddle",
            "engine": "ltx",
            "duration_seconds": 2,
            "resolution": "512p",
            "aspect_ratio": "1:1",
        },
    )
    assert r_ltx_2s.status_code == 202
    assert r_ltx_2s.json()["remaining_balance"] == 12
    st_2s = client.get(f"/api/v1/generations/{r_ltx_2s.json()['job']['id']}/status", headers=headers).json()["job"]
    assert st_2s["status"] == "completed"
    assert st_2s["credit_cost"] == 8
    assert st_2s["media"]["duration_seconds"] == 2.0
    assert fake_ltx.t2v_calls[-1].duration_seconds == 2

    # User now has 12 credits -> can afford a 3s LTX 512p (12 cr) or 3s Wan (8 cr)
    r_ltx_3s = client.post(
        "/api/v1/generations/video",
        headers={**headers, "Idempotency-Key": "ltx-fast-3s"},
        json={
            "prompt": "Sunlight shining through forest leaves",
            "engine": "ltx",
            "duration_seconds": 3,
            "resolution": "512p",
            "aspect_ratio": "16:9",
        },
    )
    assert r_ltx_3s.status_code == 202
    assert r_ltx_3s.json()["remaining_balance"] == 0

    _, token2 = _sync_user(client, "fastwan3s@example.com")
    r_wan_3s = client.post(
        "/api/v1/generations/video",
        headers={"Authorization": f"Bearer {token2}", "Idempotency-Key": "wan-fast-3s"},
        json={
            "prompt": "Misty mountain dawn",
            "engine": "wan",
            "duration_seconds": 3,
            "resolution": "480p",
            "aspect_ratio": "16:9",
        },
    )
    assert r_wan_3s.status_code == 202
    assert r_wan_3s.json()["remaining_balance"] == 12
    assert fake_wan.calls[-1].guidance_scale_2 == 1.0
    assert fake_wan.calls[-1].duration_seconds == 3
