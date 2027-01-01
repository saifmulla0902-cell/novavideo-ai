from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import threading
import time
import uuid

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.api.v1.prompts import get_prompt_ai_client
from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.models import CreditLedger, CreditWallet, GenerationJob, SystemSetting
from app.db.session import get_db
from app.main import create_app
from app.providers.base import (
    ImageCapabilities,
    ImageGenerationInput,
    ImageGenerationOutput,
    ImageProvider,
    ProviderExecutionError,
    ProviderQuotaError,
    VideoCapabilities,
    VideoGenerationInput,
    VideoGenerationOutput,
    VideoProvider,
)
from app.providers.huggingface import HuggingFaceWanVideoProvider
from app.services.credit_service import QUOTA_EXCEEDED_MESSAGE, seed_default_settings
from app.services.generation_service import (
    fail_stale_jobs,
    get_prompt_assistant,
    get_session_factory,
    get_storage_service,
    get_video_provider,
    process_video_generation_job,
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


def make_valid_mp4_bytes(size: int = 2048) -> bytes:
    header = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom"
    return header + b"\x00" * max(0, size - len(header))


class FakePromptAssistant(ImageProvider):
    def __init__(self) -> None:
        self.llama_guard_verdict = "safe"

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
            provider_name="cloudflare",
            model_id=self.model_id,
            supported_aspect_ratios=("1:1",),
            supported_qualities=("standard", "high_quality"),
            supports_negative_prompt=False,
            max_prompt_length=2048,
        )

    def run_text_chat(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int = 350,
        temperature: float = 0.0,
    ) -> str:
        sys_msg = messages[0].get("content", "") if messages else ""
        content = messages[-1]["content"]
        if "motion prompt enhancer" in sys_msg:
            return (
                '{"enhanced_prompt": "Rain gently begins falling over a dark road as people step out of parked cars to photograph playful elephants splashing in puddles, smooth cinematic tracking shot."}'
            )
        if "dikhao" in content or "dheere" in content:
            return (
                '{"detected_language": "hi-Latn", '
                '"normalized_prompt": "A futuristic city at night with glowing neon lights and camera slowly moving between buildings"}'
            )
        if "hatiyo" in content or "gadiya" in content:
            return (
                '{"detected_language": "hi-Latn", '
                '"normalized_prompt": "Rain starts falling slowly over parked cars on a road as people step out to photograph elephants playing in the rain, animate this and show me an image."}'
            )
        return f'{{"detected_language": "en", "normalized_prompt": "{content}"}}'

    def run_moderation_check(self, prompt_text: str) -> str:
        return self.llama_guard_verdict

    def generate_image(self, request: ImageGenerationInput) -> ImageGenerationOutput:
        raise NotImplementedError


class FakeVideoProvider(VideoProvider):
    def __init__(self, *, configured: bool = True) -> None:
        self.configured = configured
        self.fail_mode: str | None = None
        self.delay_seconds: float = 0.0
        self.calls: list[VideoGenerationInput] = []
        self._lock = threading.Lock()
        self.active_calls = 0
        self.max_active_calls = 0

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
            supported_durations=(4,),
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
        with self._lock:
            self.active_calls += 1
            self.max_active_calls = max(self.max_active_calls, self.active_calls)
            self.calls.append(request)

        try:
            if self.delay_seconds > 0:
                time.sleep(self.delay_seconds)
            if on_status is not None:
                on_status("generating")

            if self.fail_mode == "quota":
                raise ProviderQuotaError(QUOTA_EXCEEDED_MESSAGE)
            if self.fail_mode == "space_down":
                raise ProviderExecutionError(
                    f"Video Space '{self.model_id}' is currently unavailable (status: RUNTIME_ERROR)."
                )
            if self.fail_mode == "api_changed":
                raise ProviderExecutionError(
                    f"Video Space '{self.model_id}' changed its API and no longer exposes /generate_video."
                )

            dims = {
                "16:9": (832, 480),
                "9:16": (480, 832),
                "1:1": (640, 640),
                "4:3": (768, 576),
                "3:4": (576, 768),
            }[request.aspect_ratio]
            return VideoGenerationOutput(
                video_bytes=make_valid_mp4_bytes(4096),
                mime_type="video/mp4",
                file_extension="mp4",
                width=dims[0],
                height=dims[1],
                duration_seconds=float(request.duration_seconds),
                aspect_ratio=request.aspect_ratio,
                provider_name=self.provider_name,
                model_name=self.model_id,
            )
        finally:
            with self._lock:
                self.active_calls -= 1


class FakeStorageService(StorageService):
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
        return (
            f"{TEST_SUPABASE_URL}/storage/v1/object/sign/{self.bucket_name}/{object_path}?token=fake{suffix}",
            datetime.now(timezone.utc) + timedelta(seconds=expires_in),
        )

    def delete_object(self, object_path: str) -> None:
        self.objects.pop(object_path.lstrip("/"), None)


@pytest.fixture()
def phase6_ctx(tmp_path):
    db_file = tmp_path / "test_phase6.db"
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
        HF_TOKEN="hf_test_secret_token",
        HF_VIDEO_SPACE="Upsampler/wan-2-2-14b-text-to-video",
    )
    fake_video = FakeVideoProvider(configured=True)
    fake_prompt = FakePromptAssistant()
    fake_storage = FakeStorageService()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_session_factory] = lambda: TestingSessionLocal
    app.dependency_overrides[get_video_provider] = lambda: fake_video
    app.dependency_overrides[get_prompt_assistant] = lambda: fake_prompt
    app.dependency_overrides[get_prompt_ai_client] = lambda: fake_prompt
    app.dependency_overrides[get_storage_service] = lambda: fake_storage

    client = TestClient(app)
    return client, TestingSessionLocal, fake_video, fake_prompt, fake_storage, app


def _sync_user(client: TestClient, email: str) -> tuple[uuid.UUID, str]:
    uid = uuid.uuid4()
    token = make_test_jwt(uid, email)
    resp = client.post("/api/v1/auth/sync", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    return uid, token


def test_huggingface_provider_space_down_api_change_and_quota_unit() -> None:
    settings = Settings(
        _env_file=None,
        HF_TOKEN="hf_secret_12345",
        HF_VIDEO_SPACE="Upsampler/wan-2-2-14b-text-to-video",
    )

    # 1. Space RUNTIME_ERROR detected before calling predict
    down_http = httpx.Client(
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(200, json={"runtime": {"stage": "RUNTIME_ERROR"}})
        )
    )
    provider_down = HuggingFaceWanVideoProvider(settings, http_client=down_http)
    with pytest.raises(ProviderExecutionError, match="RUNTIME_ERROR"):
        provider_down.generate_video(
            VideoGenerationInput(original_prompt="Ocean", normalized_prompt="Ocean")
        )

    # 2. Space API changed (endpoint missing)
    running_http = httpx.Client(
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(200, json={"runtime": {"stage": "RUNNING"}})
        )
    )

    class ChangedApiClient:
        def view_api(self, **_kw):
            return {"named_endpoints": {"/different_endpoint": {"parameters": []}}}

    provider_changed = HuggingFaceWanVideoProvider(
        settings,
        http_client=running_http,
        gradio_client_factory=lambda _s, _t: ChangedApiClient(),
    )
    with pytest.raises(ProviderExecutionError, match="changed its API"):
        provider_changed.generate_video(
            VideoGenerationInput(original_prompt="Ocean", normalized_prompt="Ocean")
        )

    # 3. ZeroGPU quota error sanitized & mapped to exact user message
    class QuotaErrorClient:
        def view_api(self, **_kw):
            return {
                "named_endpoints": {
                    "/generate_video": {
                        "parameters": [
                            {"parameter_name": "prompt"},
                            {"parameter_name": "aspect_ratio", "type": {"enum": ["16:9 (832x480)"]}},
                            {"parameter_name": "duration_seconds"},
                        ]
                    }
                }
            }

        def submit(self, **_kw):
            raise RuntimeError(f"You have exceeded your GPU quota using {settings.HF_TOKEN}")

    provider_quota = HuggingFaceWanVideoProvider(
        settings,
        http_client=running_http,
        gradio_client_factory=lambda _s, _t: QuotaErrorClient(),
    )
    with pytest.raises(ProviderQuotaError, match="Today's free GPU quota is finished"):
        provider_quota.generate_video(
            VideoGenerationInput(original_prompt="Ocean", normalized_prompt="Ocean")
        )


def test_video_capabilities_unconfigured_and_unsupported_options(phase6_ctx) -> None:
    client, _, fake_video, _, _, _ = phase6_ctx
    _, token = _sync_user(client, "vcap@example.com")

    caps = client.get(
        "/api/v1/generations/video/capabilities",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert caps.status_code == 200
    data = caps.json()
    assert data["model_id"] == "Upsampler/wan-2-2-14b-text-to-video"
    assert data["supported_durations"] == [4]
    assert data["supported_resolutions"] == ["480p"]
    assert data["supported_aspect_ratios"] == ["16:9", "9:16", "1:1", "4:3", "3:4"]
    assert data["daily_video_limit"] == 15
    assert data["default_guidance_scale_2"] == 1.0

    # Unsupported duration / resolution / ratio rejected cleanly
    for bad_body in (
        {"prompt": "Sunset mountain stream", "duration_seconds": 6, "resolution": "480p", "aspect_ratio": "16:9"},
        {"prompt": "Sunset mountain stream", "duration_seconds": 4, "resolution": "720p", "aspect_ratio": "16:9"},
        {"prompt": "Sunset mountain stream", "duration_seconds": 4, "resolution": "480p", "aspect_ratio": "21:9"},
    ):
        r = client.post(
            "/api/v1/generations/video",
            headers={"Authorization": f"Bearer {token}", "Idempotency-Key": str(uuid.uuid4())},
            json=bad_body,
        )
        assert r.status_code == 422

    fake_video.configured = False
    r_unconf = client.post(
        "/api/v1/generations/video",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "v-unconf"},
        json={"prompt": "Sunset mountain stream", "duration_seconds": 4, "resolution": "480p", "aspect_ratio": "16:9"},
    )
    assert r_unconf.status_code == 503
    assert r_unconf.json()["detail"] == "AI generation provider is not configured yet."

    bal = client.get("/api/v1/credits/balance", headers={"Authorization": f"Bearer {token}"})
    assert bal.json()["video"]["balance"] == 20


def test_video_generation_multilingual_cloud_save_and_download(phase6_ctx) -> None:
    client, _, fake_video, _, fake_storage, _ = phase6_ctx
    _, token = _sync_user(client, "vcreator@example.com")

    hinglish = "Ek futuristic city dikhao jahan raat me neon lights ho aur camera dheere dheere buildings ke beech move kare."
    r1 = client.post(
        "/api/v1/generations/video",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "vid-1"},
        json={
            "prompt": hinglish,
            "negative_prompt": "blurry, distorted",
            "duration_seconds": 4,
            "resolution": "480p",
            "aspect_ratio": "16:9",
        },
    )
    assert r1.status_code == 202
    assert r1.json()["remaining_balance"] == 10
    job1_id = r1.json()["job"]["id"]

    st1 = client.get(
        f"/api/v1/generations/{job1_id}/status",
        headers={"Authorization": f"Bearer {token}"},
    ).json()["job"]
    assert st1["status"] == "completed"
    assert st1["detected_language"] == "hi-Latn"
    assert "camera slowly moving" in st1["normalized_prompt"]
    assert st1["media"] is not None
    assert st1["media"]["media_type"] == "video"
    assert st1["media"]["width"] == 832
    assert st1["media"]["height"] == 480
    assert st1["media"]["duration_seconds"] == 4.0

    # Second 4s 480p 9:16 video drains 10 -> 0
    r2 = client.post(
        "/api/v1/generations/video",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "vid-2"},
        json={"prompt": "Peaceful ocean waves at sunrise", "duration_seconds": 4, "resolution": "480p", "aspect_ratio": "9:16"},
    )
    assert r2.status_code == 202
    assert r2.json()["remaining_balance"] == 0

    # Third attempt returns Insufficient credits
    r3 = client.post(
        "/api/v1/generations/video",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "vid-3"},
        json={"prompt": "Rainy neon alley", "duration_seconds": 4, "resolution": "480p", "aspect_ratio": "1:1"},
    )
    assert r3.status_code == 400
    assert r3.json()["detail"] == "Insufficient credits"

    # Media & History endpoints expose signed MP4 preview and download
    media_res = client.get("/api/v1/media?media_type=video", headers={"Authorization": f"Bearer {token}"}).json()
    assert media_res["total"] == 2
    media_id = media_res["items"][0]["id"]
    dl = client.get(f"/api/v1/media/{media_id}/download", headers={"Authorization": f"Bearer {token}"})
    assert dl.status_code == 200
    assert dl.json()["mime_type"] == "video/mp4"
    assert ".mp4" in dl.json()["download_url"]
    assert len(fake_storage.objects) == 2
    assert len(fake_video.calls) == 2


def test_video_safety_moderation_blocks_prompt_and_negative_prompt(phase6_ctx) -> None:
    client, _, fake_video, fake_prompt, _, _ = phase6_ctx
    _, token = _sync_user(client, "vsafe@example.com")

    r_bad = client.post(
        "/api/v1/generations/video",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "vsafe-1"},
        json={"prompt": "Deepfake video of a celebrity politician", "duration_seconds": 4, "resolution": "480p", "aspect_ratio": "16:9"},
    )
    assert r_bad.status_code == 400

    fake_prompt.llama_guard_verdict = "unsafe S12"
    r_neg = client.post(
        "/api/v1/generations/video",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "vsafe-2"},
        json={"prompt": "Calm lake", "negative_prompt": "something", "duration_seconds": 4, "resolution": "480p", "aspect_ratio": "16:9"},
    )
    assert r_neg.status_code == 400
    assert len(fake_video.calls) == 0

    bal = client.get("/api/v1/credits/balance", headers={"Authorization": f"Bearer {token}"})
    assert bal.json()["video"]["balance"] == 20


def test_video_failures_and_quota_exhaustion_refund_exact_once(phase6_ctx) -> None:
    client, SessionLocal, fake_video, _, fake_storage, _ = phase6_ctx
    uid, token = _sync_user(client, "vrefund@example.com")

    for idx, mode in enumerate(("space_down", "api_changed", "quota")):
        fake_video.fail_mode = mode
        res = client.post(
            "/api/v1/generations/video",
            headers={"Authorization": f"Bearer {token}", "Idempotency-Key": f"vfail-{idx}"},
            json={"prompt": "Drone shot of sunlit pine mountains", "duration_seconds": 4, "resolution": "480p", "aspect_ratio": "16:9"},
        )
        assert res.status_code == 202
        job = client.get(
            f"/api/v1/generations/{res.json()['job']['id']}/status",
            headers={"Authorization": f"Bearer {token}"},
        ).json()["job"]
        assert job["status"] == "failed"
        assert job["refunded"] is True
        if mode == "quota":
            assert job["error_message"] == QUOTA_EXCEEDED_MESSAGE

    fake_video.fail_mode = None
    fake_storage.fail_upload = True
    res_store = client.post(
        "/api/v1/generations/video",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "vfail-store"},
        json={"prompt": "Drone shot of sunlit pine mountains", "duration_seconds": 4, "resolution": "480p", "aspect_ratio": "16:9"},
    )
    assert res_store.status_code == 202
    assert client.get(
        f"/api/v1/generations/{res_store.json()['job']['id']}/status",
        headers={"Authorization": f"Bearer {token}"},
    ).json()["job"]["refunded"] is True

    bal = client.get("/api/v1/credits/balance", headers={"Authorization": f"Bearer {token}"})
    assert bal.json()["video"]["balance"] == 20

    with SessionLocal() as db:
        refunds = list(
            db.scalars(
                select(CreditLedger).where(
                    CreditLedger.user_id == uid, CreditLedger.entry_type == "refund"
                )
            )
        )
        assert len(refunds) == 4


def test_video_provider_runs_one_job_at_a_time(phase6_ctx) -> None:
    _, SessionLocal, fake_video, _, fake_storage, _ = phase6_ctx
    fake_video.delay_seconds = 0.08

    uid = uuid.uuid4()
    with SessionLocal() as db:
        from app.db.models import Profile

        now = datetime.now(timezone.utc)
        db.add(
            Profile(
                id=uid,
                email="seq@example.com",
                signup_cycle_anchor=now,
                last_login_at=now,
                created_at=now,
                updated_at=now,
            )
        )
        db.flush()
        db.add(
            CreditWallet(
                user_id=uid,
                wallet_type="video",
                balance=20,
                daily_allowance=20,
                cycle_started_at=now,
                next_reset_at=now + timedelta(hours=24),
            )
        )
        j1 = GenerationJob(
            user_id=uid,
            job_type="text_to_video",
            status="waiting_in_queue",
            original_prompt="Job one",
            normalized_prompt="Job one",
            settings_json={"duration_seconds": 4, "resolution": "480p", "aspect_ratio": "16:9"},
            credit_cost=10,
            idempotency_key=f"{uid}:seq-1",
            created_at=now,
            updated_at=now,
        )
        j2 = GenerationJob(
            user_id=uid,
            job_type="text_to_video",
            status="waiting_in_queue",
            original_prompt="Job two",
            normalized_prompt="Job two",
            settings_json={"duration_seconds": 4, "resolution": "480p", "aspect_ratio": "16:9"},
            credit_cost=10,
            idempotency_key=f"{uid}:seq-2",
            created_at=now,
            updated_at=now,
        )
        db.add_all([j1, j2])
        db.commit()
        id1, id2 = j1.id, j2.id

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(
            process_video_generation_job,
            id1,
            session_factory=SessionLocal,
            video_provider=fake_video,
            storage_service=fake_storage,
        )
        f2 = pool.submit(
            process_video_generation_job,
            id2,
            session_factory=SessionLocal,
            video_provider=fake_video,
            storage_service=fake_storage,
        )
        f1.result()
        f2.result()

    assert fake_video.max_active_calls == 1
    assert len(fake_video.calls) == 2


def test_video_app_wide_limit_5_and_cancel_timeout_recovery(phase6_ctx) -> None:
    client, SessionLocal, _, _, _, app = phase6_ctx
    with SessionLocal() as db:
        lim_row = db.scalar(
            select(SystemSetting).where(SystemSetting.setting_key == "daily_video_generation_limit")
        )
        assert lim_row is not None
        lim_row.value_json = {"limit": 5}
        db.commit()

    _, tok_a = _sync_user(client, "vlim1@example.com")
    _, tok_b = _sync_user(client, "vlim2@example.com")
    uid_c, tok_c = _sync_user(client, "vlim3@example.com")

    # 2 videos by User A, 2 videos by User B, 1 video by User C = 5 total (app daily limit)
    for idx, tok in enumerate([tok_a, tok_a, tok_b, tok_b, tok_c]):
        r = client.post(
            "/api/v1/generations/video",
            headers={"Authorization": f"Bearer {tok}", "Idempotency-Key": f"lim-{idx}"},
            json={"prompt": f"Calm river scene number {idx}", "duration_seconds": 4, "resolution": "480p", "aspect_ratio": "16:9"},
        )
        assert r.status_code == 202

    # 6th video across the entire app hits 5/day limit cleanly without deducting User C's remaining 10 credits
    blocked = client.post(
        "/api/v1/generations/video",
        headers={"Authorization": f"Bearer {tok_c}", "Idempotency-Key": "lim-6"},
        json={"prompt": "Calm river scene blocked", "duration_seconds": 4, "resolution": "480p", "aspect_ratio": "16:9"},
    )
    assert blocked.status_code == 429
    assert blocked.json()["detail"] == QUOTA_EXCEEDED_MESSAGE

    # Test cancel in queue + stale video timeout + startup recovery refunding once
    with SessionLocal() as db:
        wallet = db.scalar(
            select(CreditWallet).where(
                CreditWallet.user_id == uid_c, CreditWallet.wallet_type == "video"
            )
        )
        assert wallet is not None and wallet.balance == 10
        queued_job = GenerationJob(
            user_id=uid_c,
            job_type="text_to_video",
            status="waiting_in_queue",
            original_prompt="Queued job to cancel",
            settings_json={"duration_seconds": 4, "resolution": "480p"},
            credit_cost=10,
            idempotency_key=f"{uid_c}:cancel-me",
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        db.add(queued_job)
        wallet.balance = 0
        db.commit()
        qid = queued_job.id

    cancel_res = client.post(
        f"/api/v1/generations/{qid}/cancel",
        headers={"Authorization": f"Bearer {tok_c}"},
    )
    assert cancel_res.status_code == 200
    assert cancel_res.json()["job"]["status"] == "cancelled"
    assert cancel_res.json()["job"]["refunded"] is True

    # Already cancelled cannot cancel or refund twice
    assert client.post(
        f"/api/v1/generations/{qid}/cancel",
        headers={"Authorization": f"Bearer {tok_c}"},
    ).status_code == 400

    # Stale timeout check + startup interrupted recovery
    with SessionLocal() as db:
        wallet = db.scalar(
            select(CreditWallet).where(
                CreditWallet.user_id == uid_c, CreditWallet.wallet_type == "video"
            )
        )
        assert wallet is not None and wallet.balance == 10
        stale = GenerationJob(
            user_id=uid_c,
            job_type="text_to_video",
            status="generating",
            original_prompt="Hung ZeroGPU job",
            settings_json={"duration_seconds": 4, "resolution": "480p"},
            credit_cost=10,
            idempotency_key=f"{uid_c}:stale-v-1",
            created_at=datetime.now(timezone.utc) - timedelta(minutes=10),
            updated_at=datetime.now(timezone.utc) - timedelta(minutes=10),
        )
        db.add(stale)
        wallet.balance = 0
        db.commit()
        assert fail_stale_jobs(db, user_id=uid_c) == 1
        assert recover_interrupted_jobs(db) == 0

    with TestClient(app):
        pass

    bal_c = client.get("/api/v1/credits/balance", headers={"Authorization": f"Bearer {tok_c}"})
    assert bal_c.json()["video"]["balance"] == 10


def test_hinglish_connector_detection_meta_strip_and_prompt_enhancer_workflow(phase6_ctx) -> None:
    from app.services.prompt_service import detect_language_heuristic

    # Casual Hinglish spellings with connectors must detect hi-Latn while English stays en
    assert (
        detect_language_heuristic(
            "rod pe khada ho our barish ka mosam ho our dhire dhire rain aa raaha hai "
            "our jo gadiya khadi hai usme ke log uatar kar hatiyo ki photo khich rahe hai our hati khel rahe hai"
        )
        == "hi-Latn"
    )
    assert detect_language_heuristic("hathi road pe chal raha h") == "hi-Latn"
    assert detect_language_heuristic("Our calm ocean waves at sunrise") == "en"
    assert detect_language_heuristic("Wide sunset valley road") == "en"

    client, _, fake_video, _, _, _ = phase6_ctx
    _, token = _sync_user(client, "enhancer@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    hinglish = "gadiya khadi hai log uatar kar hatiyo ki photo khich rahe hai"
    # 1. Analyze endpoint strips accidental meta-phrases and preserves video actions
    an_res = client.post(
        "/api/v1/prompts/analyze",
        headers=headers,
        json={"prompt": hinglish, "media_type": "video"},
    )
    assert an_res.status_code == 200
    an_data = an_res.json()
    assert an_data["detected_language"] == "hi-Latn"
    assert "elephants playing" in an_data["normalized_prompt"]
    assert "show me an image" not in an_data["normalized_prompt"].lower()
    assert "animate this" not in an_data["normalized_prompt"].lower()

    # 2. Optional enhancer returns editable motion prompt preview without charging video credits
    enh_res = client.post(
        "/api/v1/prompts/enhance",
        headers=headers,
        json={"prompt": hinglish, "mode": "text_to_video"},
    )
    assert enh_res.status_code == 200
    enh_data = enh_res.json()
    assert enh_data["is_safe"] is True
    assert enh_data["original_prompt"] == hinglish
    assert "elephants" in enh_data["normalized_prompt"].lower()
    assert "tracking shot" in enh_data["enhanced_prompt"].lower()
    assert client.get("/api/v1/credits/balance", headers=headers).json()["video"]["balance"] == 20

    # 3. Unsafe draft returns is_safe=False without wasting credits
    bad_enh = client.post(
        "/api/v1/prompts/enhance",
        headers=headers,
        json={"prompt": "Deepfake video of a politician at rally", "mode": "text_to_video"},
    )
    assert bad_enh.status_code == 200
    assert bad_enh.json()["is_safe"] is False

    # 4. Unsafe enhanced_prompt override is blocked BEFORE charging video credits
    bad_override = client.post(
        "/api/v1/generations/video",
        headers={**headers, "Idempotency-Key": "enh-unsafe-override"},
        json={
            "prompt": hinglish,
            "enhanced_prompt": "Fake nude scene of a celebrity politician",
            "duration_seconds": 4,
            "resolution": "480p",
            "aspect_ratio": "16:9",
        },
    )
    assert bad_override.status_code == 400
    assert client.get("/api/v1/credits/balance", headers=headers).json()["video"]["balance"] == 20

    # 5. Safe generation with reviewed enhanced_prompt + custom steps & guidance preserves BOTH original and sent prompts
    gen = client.post(
        "/api/v1/generations/video",
        headers={**headers, "Idempotency-Key": "enh-gen-1"},
        json={
            "prompt": hinglish,
            "enhanced_prompt": enh_data["enhanced_prompt"],
            "duration_seconds": 4,
            "resolution": "480p",
            "aspect_ratio": "16:9",
            "steps": 6,
            "guidance_scale": 1.5,
            "guidance_scale_2": 3.5,
        },
    )
    assert gen.status_code == 202
    job_id = gen.json()["job"]["id"]
    job = client.get(f"/api/v1/generations/{job_id}/status", headers=headers).json()["job"]
    assert job["status"] == "completed"
    assert job["original_prompt"] == hinglish
    assert job["normalized_prompt"] == enh_data["enhanced_prompt"]
    assert job["settings_json"]["used_prompt_enhancer"] is True
    assert job["settings_json"]["literal_normalized_prompt"] == an_data["normalized_prompt"]
    assert job["settings_json"]["steps"] == 6
    assert job["settings_json"]["guidance_scale"] == 1.5
    assert job["settings_json"]["guidance_scale_2"] == 3.5

    sent_input = fake_video.calls[-1]
    assert sent_input.original_prompt == hinglish
    assert sent_input.normalized_prompt == enh_data["enhanced_prompt"]
    assert sent_input.steps == 6
    assert sent_input.guidance_scale == 1.5
    assert sent_input.guidance_scale_2 == 3.5


def test_huggingface_provider_forwards_steps_and_clamps_guidance_bounds(tmp_path) -> None:
    running_http = httpx.Client(
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(200, json={"runtime": {"stage": "RUNNING"}})
        )
    )
    out_file = tmp_path / "wan_out.mp4"
    out_file.write_bytes(make_valid_mp4_bytes(4096))

    captured_submit: dict = {}

    class BoundedGradioJob:
        def done(self):
            return True

        def status(self):
            return None

        def result(self, timeout=15):
            return str(out_file)

    class BoundedGradioClient:
        def view_api(self, **_kw):
            return {
                "named_endpoints": {
                    "/generate_video": {
                        "parameters": [
                            {"parameter_name": "prompt"},
                            {"parameter_name": "aspect_ratio", "type": {"enum": ["16:9 (832x480)", "9:16 (480x832)", "1:1 (640x640)"]}},
                            {"parameter_name": "duration_seconds"},
                            {"parameter_name": "steps", "type": {"minimum": 4, "maximum": 6}},
                            {"parameter_name": "guidance_scale", "type": {"minimum": 1.0, "maximum": 3.0}},
                            {"parameter_name": "guidance_scale_2", "type": {"minimum": 1.0, "maximum": 4.0}},
                        ]
                    }
                }
            }

        def submit(self, **kwargs):
            captured_submit.update(kwargs)
            out_file.write_bytes(make_valid_mp4_bytes(4096))
            return BoundedGradioJob()

    settings = Settings(
        _env_file=None,
        HF_TOKEN="hf_secret_12345",
        HF_VIDEO_SPACE="Upsampler/wan-2-2-14b-text-to-video",
    )
    provider = HuggingFaceWanVideoProvider(
        settings,
        http_client=running_http,
        gradio_client_factory=lambda _s, _t: BoundedGradioClient(),
    )
    caps = provider.capabilities()
    assert caps.supported_durations == (3, 4)
    assert caps.default_guidance_scale_2 == 1.0

    # Default 3s request uses guidance_scale_2=1.0 (avoiding 2.2x ZeroGPU CFG multiplier)
    provider.generate_video(
        VideoGenerationInput(
            original_prompt="Short wave",
            normalized_prompt="Short wave",
            duration_seconds=3,
            resolution="480p",
            aspect_ratio="16:9",
        )
    )
    assert captured_submit["duration_seconds"] == 3.0
    assert captured_submit["guidance_scale_2"] == 1.0

    res = provider.generate_video(
        VideoGenerationInput(
            original_prompt="Elephants walking in slow falling rain",
            normalized_prompt="Elephants walking in slow falling rain, smooth camera tracking",
            duration_seconds=4,
            resolution="480p",
            aspect_ratio="16:9",
            steps=8,
            guidance_scale=1.5,
            guidance_scale_2=5.0,
        )
    )
    assert res.aspect_ratio == "16:9"
    assert res.width == 832 and res.height == 480
    assert captured_submit["steps"] == 6  # clamped to Space max=6
    assert captured_submit["guidance_scale"] == 1.5
    assert captured_submit["guidance_scale_2"] == 4.0  # clamped to Space max=4.0
    assert "still image" in captured_submit["negative_prompt"]
