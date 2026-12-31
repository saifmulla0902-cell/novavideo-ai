from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from io import BytesIO
import subprocess
import tempfile
import threading
import time
import uuid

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
from app.services.credit_service import (
    QUOTA_EXCEEDED_MESSAGE,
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
)
from app.services.storage_service import StorageService
from app.services.video_concat_service import (
    _parse_mp4_duration_seconds,
    extract_last_frame_png,
    join_mp4_clips,
    resolve_ffmpeg_executable,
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


def make_pil_png(width: int = 832, height: int = 480, color: tuple[int, int, int] = (30, 140, 210)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def make_synthetic_mp4(duration_seconds: int = 3, color: str = "blue", width: int = 320, height: int = 180) -> bytes:
    exe = resolve_ffmpeg_executable()
    if exe:
        with tempfile.TemporaryDirectory() as tmp:
            out_path = f"{tmp}/clip.mp4"
            res = subprocess.run(
                [
                    exe,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    f"color=c={color}:s={width}x{height}:r=16:d={duration_seconds}",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "ultrafast",
                    "-pix_fmt",
                    "yuv420p",
                    out_path,
                ],
                capture_output=True,
                timeout=30,
                check=False,
            )
            if res.returncode == 0:
                with open(out_path, "rb") as f:
                    data = f.read()
                if len(data) >= 1024:
                    return data
    header = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom"
    return header + b"\x00" * 2048


class FakeExtendedVisionProvider(ImageProvider):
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
            supported_aspect_ratios=("1:1",),
            supported_qualities=("standard", "high_quality"),
            supports_negative_prompt=False,
            max_prompt_length=1500,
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
        sys_msg = messages[0].get("content", "") if messages else ""
        if "anti-deepfake" in sys_msg:
            return "ALLOW"
        content = messages[-1]["content"]
        return f'{{"detected_language": "en", "normalized_prompt": "{content}"}}'

    def run_moderation_check(self, prompt_text: str) -> str:
        return "safe"

    def inspect_image_safety(self, image_bytes: bytes, *, mime_type: str = "image/png") -> VisionSafetyResult:
        return VisionSafetyResult(
            is_safe=True,
            contains_real_person=False,
            is_minor=False,
            summary="Scenic mountain lake",
            reason=None,
        )


class FakeChainedT2VProvider(VideoProvider):
    def __init__(self) -> None:
        self.calls: list[VideoGenerationInput] = []
        self.fail_on_call = False
        self.gpu_seconds_per_call = 40
        self._lock = threading.Lock()
        self.active = 0
        self.max_active = 0

    @property
    def provider_name(self) -> str:
        return "huggingface_zerogpu"

    @property
    def model_id(self) -> str:
        return "Upsampler/wan-2-2-14b-text-to-video"

    def is_configured(self) -> bool:
        return True

    def supports_clip_chaining(self) -> bool:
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

    def generate_video(
        self,
        request: VideoGenerationInput,
        *,
        on_status: Callable[[str], None] | None = None,
    ) -> VideoGenerationOutput:
        with self._lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            self.calls.append(request)
            if self.fail_on_call:
                raise ProviderExecutionError("Clip 1 Space failed")
            dims = {"16:9": (832, 480), "9:16": (480, 832), "1:1": (640, 640)}[request.aspect_ratio]
            clip = make_synthetic_mp4(request.duration_seconds, color="blue")
            return VideoGenerationOutput(
                video_bytes=clip,
                mime_type="video/mp4",
                file_extension="mp4",
                width=dims[0],
                height=dims[1],
                duration_seconds=float(request.duration_seconds),
                aspect_ratio=request.aspect_ratio,
                provider_name=self.provider_name,
                model_name=self.model_id,
                gpu_seconds_used=self.gpu_seconds_per_call,
            )
        finally:
            with self._lock:
                self.active -= 1


class FakeChainedI2VProvider(VideoProvider):
    def __init__(self, shared_t2v: FakeChainedT2VProvider) -> None:
        self.shared_t2v = shared_t2v
        self.calls: list[VideoGenerationInput] = []
        self.source_frame_hashes: list[bytes] = []
        self.fail_mode: str | None = None
        self.fail_after_n_calls: int | None = None
        self.gpu_seconds_per_call = 60

    @property
    def provider_name(self) -> str:
        return "huggingface_zerogpu"

    @property
    def model_id(self) -> str:
        return "zerogpu-aoti/wan2-2-fp8da-aoti-faster"

    def is_configured(self) -> bool:
        return True

    def supports_clip_chaining(self) -> bool:
        return True

    def capabilities(self) -> VideoCapabilities:
        return self.i2v_capabilities()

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
        raise NotImplementedError

    def generate_image_to_video(
        self,
        request: VideoGenerationInput,
        *,
        on_status: Callable[[str], None] | None = None,
    ) -> VideoGenerationOutput:
        with self.shared_t2v._lock:
            self.shared_t2v.active += 1
            self.shared_t2v.max_active = max(self.shared_t2v.max_active, self.shared_t2v.active)
        try:
            self.calls.append(request)
            assert request.source_image_path is not None
            with open(request.source_image_path, "rb") as f:
                self.source_frame_hashes.append(f.read()[:128])
            if self.fail_after_n_calls is None or len(self.calls) >= self.fail_after_n_calls:
                if self.fail_mode == "quota":
                    raise ProviderQuotaError(QUOTA_EXCEEDED_MESSAGE)
                if self.fail_mode == "error":
                    raise ProviderExecutionError("Clip 2 Space execution error")

            clip = make_synthetic_mp4(request.duration_seconds, color="green")
            return VideoGenerationOutput(
                video_bytes=clip,
                mime_type="video/mp4",
                file_extension="mp4",
                width=832,
                height=480,
                duration_seconds=float(request.duration_seconds),
                aspect_ratio=request.aspect_ratio,
                provider_name=self.provider_name,
                model_name=self.model_id,
                gpu_seconds_used=self.gpu_seconds_per_call,
            )
        finally:
            with self.shared_t2v._lock:
                self.shared_t2v.active -= 1


class InMemoryStorage(StorageService):
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}

    @property
    def bucket_name(self) -> str:
        return "novavideo-media"

    def is_configured(self) -> bool:
        return True

    def upload_bytes(self, object_path: str, data: bytes, content_type: str) -> str:
        self.objects[object_path] = (data, content_type)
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
def extended_ctx(tmp_path):
    db_file = tmp_path / "test_extended.db"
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

    with SessionLocal() as db:
        seed_default_settings(db)

    fake_vision = FakeExtendedVisionProvider()
    fake_t2v = FakeChainedT2VProvider()
    fake_i2v = FakeChainedI2VProvider(fake_t2v)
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
    app.dependency_overrides[get_video_provider] = lambda: fake_t2v
    app.dependency_overrides[get_video_i2v_provider] = lambda: fake_i2v
    app.dependency_overrides[get_storage_service] = lambda: fake_storage

    with TestClient(app) as client:
        yield client, SessionLocal, fake_t2v, fake_i2v, fake_storage

    app.dependency_overrides.clear()
    engine.dispose()


def _sync_user(client: TestClient, email: str) -> tuple[uuid.UUID, str]:
    uid = uuid.uuid4()
    token = make_test_jwt(uid, email)
    r = client.post("/api/v1/auth/sync", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    return uid, token


def test_ffmpeg_last_frame_and_concat_produces_real_6s_and_8s_durations(monkeypatch) -> None:
    if not resolve_ffmpeg_executable():
        pytest.skip("FFmpeg binary not installed yet in environment")

    clip_3a = make_synthetic_mp4(3, color="blue")
    clip_3b = make_synthetic_mp4(3, color="green")
    last_frame = extract_last_frame_png(clip_3a)
    assert last_frame[:8] == b"\x89PNG\r\n\x1a\n"

    joined_6, dur_6 = join_mp4_clips(clip_3a, clip_3b, target_width=320, target_height=180)
    assert b"ftyp" in joined_6[:64]
    parsed_6 = _parse_mp4_duration_seconds(joined_6)
    assert parsed_6 is not None and 5.5 <= parsed_6 <= 6.5
    assert dur_6 == parsed_6

    clip_4a = make_synthetic_mp4(4, color="red")
    clip_4b = make_synthetic_mp4(4, color="yellow")
    joined_8, dur_8 = join_mp4_clips(clip_4a, clip_4b, target_width=320, target_height=180)
    parsed_8 = _parse_mp4_duration_seconds(joined_8)
    assert parsed_8 is not None and 7.5 <= parsed_8 <= 8.5
    assert dur_8 == parsed_8


def test_chained_t2v_6s_15cr_and_8s_20cr_execution(extended_ctx, monkeypatch) -> None:
    client, SessionLocal, fake_t2v, fake_i2v, fake_storage = extended_ctx
    # If system ffmpeg isn't installed in test container yet, stub concat cleanly
    if not resolve_ffmpeg_executable():
        monkeypatch.setattr(
            "app.services.generation_service.is_ffmpeg_available", lambda: True
        )
        monkeypatch.setattr(
            "app.services.generation_service.extract_last_frame_png",
            lambda _b: make_pil_png(832, 480),
        )
        monkeypatch.setattr(
            "app.services.generation_service.join_mp4_clips",
            lambda c1, c2, **_kw: (c1 + c2, 6.0 if len(fake_t2v.calls) == 1 else 8.0),
        )

    uid, token = _sync_user(client, "chain_t2v@example.com")

    caps = client.get(
        "/api/v1/generations/video/capabilities",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert caps.status_code == 200
    assert caps.json()["supported_durations"] == [4, 6, 8]
    assert caps.json()["supported_resolutions"] == ["480p"]

    # 720p rejected cleanly without charging credits
    bad_res = client.post(
        "/api/v1/generations/video",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "bad-720p"},
        json={"prompt": "Golden sunset valley", "duration_seconds": 6, "resolution": "720p", "aspect_ratio": "16:9"},
    )
    assert bad_res.status_code == 422

    # 1) 6s 480p Text-to-Video -> 15 credits -> calls 3s T2V + last frame + 3s I2V
    res_6s = client.post(
        "/api/v1/generations/video",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "t2v-6s-1"},
        json={"prompt": "Mountain river flowing gently", "duration_seconds": 6, "resolution": "480p", "aspect_ratio": "16:9"},
    )
    assert res_6s.status_code == 202
    assert res_6s.json()["remaining_balance"] == 5
    job6 = client.get(
        f"/api/v1/generations/{res_6s.json()['job']['id']}/status",
        headers={"Authorization": f"Bearer {token}"},
    ).json()["job"]
    assert job6["credit_cost"] == 15
    assert job6["status"] == "completed"
    assert job6["media"] is not None
    assert 5.5 <= job6["media"]["duration_seconds"] <= 6.5
    assert len(fake_t2v.calls) == 1
    assert fake_t2v.calls[0].duration_seconds == 3
    assert len(fake_i2v.calls) == 1
    assert fake_i2v.calls[0].duration_seconds == 3
    assert len(fake_i2v.source_frame_hashes) == 1
    assert fake_i2v.source_frame_hashes[0].startswith(b"\x89PNG\r\n\x1a\n")
    assert fake_t2v.max_active == 1

    # Quote for 8s shows 20 credits and cannot afford with only 5 left
    q8 = client.post(
        "/api/v1/generations/quote",
        headers={"Authorization": f"Bearer {token}"},
        json={"media_type": "video", "duration_seconds": 8, "resolution": "480p", "job_type": "text_to_video"},
    )
    assert q8.status_code == 200
    assert q8.json()["credit_cost"] == 20
    assert q8.json()["can_afford"] is False

    # Top up user to 20 credits cleanly in test DB for 8s test
    with SessionLocal() as db:
        w = db.scalar(
            select(CreditWallet).where(
                CreditWallet.user_id == uid, CreditWallet.wallet_type == "video"
            )
        )
        assert w is not None
        w.balance = 20
        db.commit()

    # 2) 8s 480p Text-to-Video -> 20 credits -> calls 4s T2V + last frame + 4s I2V
    res_8s = client.post(
        "/api/v1/generations/video",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "t2v-8s-1"},
        json={"prompt": "Ocean waves rolling under sunset", "duration_seconds": 8, "resolution": "480p", "aspect_ratio": "16:9"},
    )
    assert res_8s.status_code == 202
    assert res_8s.json()["remaining_balance"] == 0
    job8 = client.get(
        f"/api/v1/generations/{res_8s.json()['job']['id']}/status",
        headers={"Authorization": f"Bearer {token}"},
    ).json()["job"]
    assert job8["credit_cost"] == 20
    assert job8["status"] == "completed"
    assert 7.5 <= job8["media"]["duration_seconds"] <= 8.5
    assert fake_t2v.calls[1].duration_seconds == 4
    assert fake_i2v.calls[1].duration_seconds == 4
    assert len(fake_storage.objects) == 2


def test_chained_i2v_6s_and_mid_chain_failure_refunds_full_cost_while_recording_clip1_gpu(
    extended_ctx, monkeypatch
) -> None:
    client, SessionLocal, fake_t2v, fake_i2v, _ = extended_ctx
    if not resolve_ffmpeg_executable():
        monkeypatch.setattr(
            "app.services.generation_service.is_ffmpeg_available", lambda: True
        )
        monkeypatch.setattr(
            "app.services.generation_service.extract_last_frame_png",
            lambda _b: make_pil_png(832, 480),
        )
        monkeypatch.setattr(
            "app.services.generation_service.join_mp4_clips",
            lambda c1, c2, **_kw: (c1 + c2, 6.0),
        )

    uid, token = _sync_user(client, "chain_i2v@example.com")
    src_img = make_pil_png(832, 480)

    # First verify I2V capabilities list [4, 6, 8]
    i2v_caps = client.get(
        "/api/v1/generations/video-i2v/capabilities",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert i2v_caps.status_code == 200
    assert i2v_caps.json()["supported_durations"] == [4, 6, 8]

    # Mid-chain failure during 8s T2V: Clip 1 (40s) finishes, Clip 2 fails quota -> full 20cr refunded once, 40s GPU recorded!
    fake_i2v.fail_mode = "quota"
    r_fail = client.post(
        "/api/v1/generations/video",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "midchain-fail-1"},
        json={"prompt": "Wind through pine forest", "duration_seconds": 8, "resolution": "480p", "aspect_ratio": "16:9"},
    )
    assert r_fail.status_code == 202
    st_fail = client.get(
        f"/api/v1/generations/{r_fail.json()['job']['id']}/status",
        headers={"Authorization": f"Bearer {token}"},
    ).json()["job"]
    assert st_fail["status"] == "failed"
    assert st_fail["refunded"] is True

    bal_after_fail = client.get("/api/v1/credits/balance", headers={"Authorization": f"Bearer {token}"}).json()
    assert bal_after_fail["video"]["balance"] == 20
    assert bal_after_fail["app_daily_usage"]["hf_gpu_seconds_used"] == 40

    # Succeed on 6s I2V (two 3s I2V calls chained -> 15 credits deducted, 5 left, +120s GPU recorded)
    fake_i2v.fail_mode = None
    fake_i2v.calls.clear()
    r_i2v6 = client.post(
        "/api/v1/generations/video-i2v",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "i2v-6s-ok"},
        data={
            "prompt": "Clouds drifting across sunlit peaks",
            "duration_seconds": "6",
            "resolution": "480p",
            "confirm_image_rights": "true",
        },
        files={"image": ("peaks.png", src_img, "image/png")},
    )
    assert r_i2v6.status_code == 202
    body6 = r_i2v6.json()
    assert body6["remaining_balance"] == 5
    job_i2v6 = client.get(
        f"/api/v1/generations/{body6['job']['id']}/status",
        headers={"Authorization": f"Bearer {token}"},
    ).json()["job"]
    assert job_i2v6["credit_cost"] == 15
    assert job_i2v6["status"] == "completed"
    assert len(fake_i2v.calls) == 2
    assert fake_i2v.calls[0].duration_seconds == 3
    assert fake_i2v.calls[1].duration_seconds == 3

    with SessionLocal() as db:
        used_secs, _ = get_hf_gpu_seconds_usage(db)
        assert used_secs == 40 + 120
        refund_rows = list(
            db.scalars(
                select(CreditLedger).where(
                    CreditLedger.user_id == uid, CreditLedger.entry_type == "refund"
                )
            )
        )
        assert len(refund_rows) == 1
        assert refund_rows[0].amount_delta == 20


def test_chained_video_blocked_before_charge_when_gpu_budget_low(extended_ctx, monkeypatch) -> None:
    client, SessionLocal, fake_t2v, _, _ = extended_ctx
    if not resolve_ffmpeg_executable():
        monkeypatch.setattr("app.services.generation_service.is_ffmpeg_available", lambda: True)

    _, token = _sync_user(client, "lowgpu@example.com")
    with SessionLocal() as db:
        row = db.scalar(
            select(SystemSetting).where(SystemSetting.setting_key == "daily_hf_gpu_seconds_limit")
        )
        assert row is not None
        row.value_json = {"limit": 80}  # Enough for single 4s (40s) but NOT chained 6s (100s)
        db.commit()

    blocked = client.post(
        "/api/v1/generations/video",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "lowgpu-6s"},
        json={"prompt": "Calm lake fog", "duration_seconds": 6, "resolution": "480p", "aspect_ratio": "16:9"},
    )
    assert blocked.status_code == 429
    assert blocked.json()["detail"] == QUOTA_EXCEEDED_MESSAGE
    assert len(fake_t2v.calls) == 0
