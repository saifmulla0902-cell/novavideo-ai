from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
import subprocess
import tempfile
import uuid

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import httpx
import jwt
from PIL import Image
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.api.v1.prompts import get_prompt_ai_client
from app.core.config import Settings, get_settings
from app.core.crypto import (
    BYOKDecryptionError,
    BYOKNotConfiguredError,
    decrypt_secret,
    encrypt_secret,
    redact_hf_tokens,
)
from app.db.base import Base
from app.db.models import (
    CreditLedger,
    CreditWallet,
    GenerationJob,
    SystemSetting,
    UserProviderToken,
)
from app.db.session import get_db
from app.main import create_app
from app.providers.base import (
    ImageCapabilities,
    ImageEditCapabilities,
    ImageGenerationInput,
    ImageGenerationOutput,
    ImageProvider,
    VisionSafetyResult,
)
from app.providers.huggingface import (
    HuggingFaceLTXVideoProvider,
    HuggingFaceWanI2VProvider,
    HuggingFaceWanVideoProvider,
)
from app.services.byok_service import has_user_hf_token
from app.services.credit_service import (
    QUOTA_EXCEEDED_MESSAGE,
    get_hf_gpu_seconds_usage,
    record_hf_gpu_seconds_usage,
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
    process_video_generation_job,
)
from app.services.storage_service import StorageService
from app.services.video_concat_service import resolve_ffmpeg_executable

TEST_JWT_SECRET = "test-super-secret-hs256-key-with-at-least-32-bytes"
TEST_SUPABASE_URL = "https://exampleproject.supabase.co"

APP_HF_TOKEN = "hf_app_shared_tok_001"
USER_A_TOKEN_1 = "hf_userA_priv_tok_111"
USER_A_TOKEN_2 = "hf_userA_priv_tok_222"
USER_B_TOKEN = "hf_userB_priv_tok_333"
BAD_PERSONAL_TOKEN = "hf_userA_bad_tok_401"
QUOTA_PERSONAL_TOKEN = "hf_userA_quota_tok_429"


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


def make_pil_png(width: int = 832, height: int = 480) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (width, height), (35, 115, 205)).save(buf, format="PNG")
    return buf.getvalue()


def make_synthetic_mp4(duration_seconds: int = 3, color: str = "blue") -> bytes:
    exe = resolve_ffmpeg_executable()
    if exe:
        with tempfile.TemporaryDirectory() as tmp:
            out_path = str(Path(tmp) / "clip.mp4")
            res = subprocess.run(
                [
                    exe,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    f"color=c={color}:s=320x180:r=16:d={duration_seconds}",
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
                data = Path(out_path).read_bytes()
                if len(data) >= 1024:
                    return data
    header = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom"
    return header + b"\x00" * 2048


class FakeBYOKAssistant(ImageProvider):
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
        return VisionSafetyResult(
            is_safe=True,
            contains_real_person=False,
            is_minor=False,
            summary="Clean scenic landscape",
            reason=None,
        )


class FakeStorageService(StorageService):
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}

    @property
    def bucket_name(self) -> str:
        return "novavideo-private"

    def is_configured(self) -> bool:
        return True

    def upload_bytes(self, object_path: str, content: bytes, content_type: str) -> str:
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


class MockHFRecorder:
    """Tracks exact tokens used by HTTP status checks and Gradio submissions across all video engines."""

    def __init__(self) -> None:
        self.http_tokens: list[tuple[str, str]] = []
        self.gradio_calls: list[tuple[str, str]] = []
        self.invalid_tokens: set[str] = set()
        self.http_quota_tokens: set[str] = set()
        self.gradio_quota_tokens: set[str] = set()
        self.fail_on_i2v_space_quota: bool = False

    def build_http_client(self) -> httpx.Client:
        recorder = self

        def _handler(request: httpx.Request) -> httpx.Response:
            auth = request.headers.get("Authorization", "")
            token = auth.removeprefix("Bearer ").strip()
            space_path = request.url.path.split("/api/spaces/")[-1]
            recorder.http_tokens.append((space_path, token))
            if token in recorder.invalid_tokens:
                return httpx.Response(
                    401,
                    json={"error": f"Unauthorized access for token {token}"},
                )
            if token in recorder.http_quota_tokens:
                return httpx.Response(
                    429,
                    json={"error": f"ZeroGPU quota exceeded for token {token}"},
                )
            return httpx.Response(200, json={"runtime": {"stage": "RUNNING"}})

        return httpx.Client(transport=httpx.MockTransport(_handler))

    def gradio_factory(self, space_id: str, hf_token: str):
        recorder = self
        recorder.gradio_calls.append((space_id, hf_token))

        class _FakeGradioJob:
            def __init__(self, path_str: str) -> None:
                self._path_str = path_str

            def done(self) -> bool:
                return True

            def status(self):
                code = type("Code", (), {"name": "PROCESSING"})()
                return type("Status", (), {"code": code})()

            def result(self, timeout: int = 15):
                return (self._path_str, 42)

            def cancel(self) -> None:
                return None

        class _FakeGradioClient:
            def view_api(self, **_kwargs):
                return {
                    "named_endpoints": {
                        "/generate_video": {
                            "parameters": [
                                {"parameter_name": "input_image"},
                                {"parameter_name": "end_image"},
                                {"parameter_name": "prompt"},
                                {
                                    "parameter_name": "aspect_ratio",
                                    "type": {"enum": ["16:9 (832x480)", "9:16 (480x832)", "1:1 (640x640)"]},
                                },
                                {"parameter_name": "steps"},
                                {"parameter_name": "negative_prompt"},
                                {"parameter_name": "duration_seconds"},
                                {"parameter_name": "duration"},
                                {"parameter_name": "height"},
                                {"parameter_name": "width"},
                                {"parameter_name": "enhance_prompt"},
                                {"parameter_name": "guidance_scale"},
                                {"parameter_name": "guidance_scale_2"},
                                {"parameter_name": "seed"},
                                {"parameter_name": "randomize_seed"},
                            ]
                        }
                    }
                }

            def submit(self, **kwargs):
                if hf_token in recorder.gradio_quota_tokens:
                    raise RuntimeError(f"You have exceeded your GPU quota using {hf_token}")
                if recorder.fail_on_i2v_space_quota and "image-to-video" in space_id or (
                    recorder.fail_on_i2v_space_quota and "fp8da" in space_id
                ):
                    raise RuntimeError(f"You have exceeded your ZeroGPU quota using {hf_token}")
                dur = int(kwargs.get("duration_seconds") or kwargs.get("duration") or 3)
                color = "green" if ("image-to-video" in space_id or "fp8da" in space_id) else "blue"
                mp4_bytes = make_synthetic_mp4(duration_seconds=max(2, dur), color=color)
                with tempfile.NamedTemporaryFile(delete=False, suffix=".mp4") as tmp:
                    tmp.write(mp4_bytes)
                    return _FakeGradioJob(tmp.name)

        return _FakeGradioClient()


def _build_byok_env(tmp_path, *, hf_token: str | None = APP_HF_TOKEN, byok_key: str | None = None):
    db_file = tmp_path / "test_byok.db"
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

    key_val = (
        Fernet.generate_key().decode("ascii")
        if byok_key == "auto"
        else byok_key
    )
    settings_holder: dict[str, Settings] = {
        "current": Settings(
            _env_file=None,
            SUPABASE_URL=TEST_SUPABASE_URL,
            SUPABASE_PUBLISHABLE_KEY="sb_publishable_test",
            SUPABASE_SECRET_KEY="sb_secret_test",
            SUPABASE_JWT_SECRET=TEST_JWT_SECRET,
            DATABASE_URL=f"sqlite:///{db_file}",
            HF_TOKEN=hf_token,
            HF_VIDEO_SPACE="Upsampler/wan-2-2-14b-text-to-video",
            HF_I2V_SPACE="zerogpu-aoti/wan2-2-fp8da-aoti-faster",
            HF_LTX_VIDEO_SPACE="Upsampler/ltx-video",
            BYOK_ENCRYPTION_KEY=key_val,
        )
    }

    recorder = MockHFRecorder()
    http_client = recorder.build_http_client()
    base_settings = settings_holder["current"]

    wan_t2v = HuggingFaceWanVideoProvider(
        base_settings,
        http_client=http_client,
        gradio_client_factory=recorder.gradio_factory,
    )
    wan_i2v = HuggingFaceWanI2VProvider(
        base_settings,
        http_client=http_client,
        gradio_client_factory=recorder.gradio_factory,
    )
    ltx_vid = HuggingFaceLTXVideoProvider(
        base_settings,
        http_client=http_client,
        gradio_client_factory=recorder.gradio_factory,
    )
    fake_assistant = FakeBYOKAssistant()
    fake_storage = FakeStorageService()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings_holder["current"]
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_session_factory] = lambda: TestingSessionLocal
    app.dependency_overrides[get_video_provider] = lambda: wan_t2v
    app.dependency_overrides[get_video_i2v_provider] = lambda: wan_i2v
    app.dependency_overrides[get_ltx_video_provider] = lambda: ltx_vid
    app.dependency_overrides[get_image_provider] = lambda: fake_assistant
    app.dependency_overrides[get_prompt_assistant] = lambda: fake_assistant
    app.dependency_overrides[get_prompt_ai_client] = lambda: fake_assistant
    app.dependency_overrides[get_storage_service] = lambda: fake_storage

    client = TestClient(app)
    return client, TestingSessionLocal, recorder, fake_storage, settings_holder


def _sync_user(client: TestClient, email: str) -> tuple[uuid.UUID, str]:
    uid = uuid.uuid4()
    token = make_test_jwt(uid, email)
    resp = client.post("/api/v1/auth/sync", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    return uid, token


def test_byok_crypto_roundtrip_key_variants_and_redaction() -> None:
    fernet_key = Fernet.generate_key().decode("ascii")
    s_fernet = Settings(_env_file=None, BYOK_ENCRYPTION_KEY=fernet_key)
    ciphertext = encrypt_secret(USER_A_TOKEN_1, s_fernet)
    assert ciphertext != USER_A_TOKEN_1
    assert "hf_" not in ciphertext
    assert decrypt_secret(ciphertext, s_fernet) == USER_A_TOKEN_1

    s_phrase = Settings(_env_file=None, BYOK_ENCRYPTION_KEY="byok-passphrase-at-least-16-chars")
    ct_phrase = encrypt_secret(USER_A_TOKEN_2, s_phrase)
    assert "hf_" not in ct_phrase
    assert decrypt_secret(ct_phrase, s_phrase) == USER_A_TOKEN_2

    with pytest.raises(BYOKDecryptionError):
        decrypt_secret(ct_phrase, s_fernet)
    with pytest.raises(BYOKDecryptionError):
        decrypt_secret("not-valid-fernet-token", s_fernet)

    s_missing = Settings(_env_file=None, BYOK_ENCRYPTION_KEY=None)
    with pytest.raises(BYOKNotConfiguredError):
        encrypt_secret(USER_A_TOKEN_1, s_missing)

    scrubbed = redact_hf_tokens(
        f"Auth failed for {USER_A_TOKEN_1} and secondary {USER_B_TOKEN}",
        extra_token=USER_A_TOKEN_1,
    )
    assert USER_A_TOKEN_1 not in scrubbed
    assert USER_B_TOKEN not in scrubbed
    assert "hf_" not in scrubbed


def test_settings_hf_token_crud_security_and_user_isolation(tmp_path) -> None:
    client, SessionLocal, _, _, settings_holder = _build_byok_env(tmp_path, byok_key="auto")

    # Unauthenticated calls rejected
    assert client.get("/api/v1/settings/hf-token").status_code == 401
    assert client.put("/api/v1/settings/hf-token", json={"hf_token": USER_A_TOKEN_1}).status_code == 401
    assert client.delete("/api/v1/settings/hf-token").status_code == 401

    uid_a, token_a = _sync_user(client, "alice-byok@example.com")
    uid_b, token_b = _sync_user(client, "bob-byok@example.com")
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    init_res = client.get("/api/v1/settings/hf-token", headers=headers_a)
    assert init_res.status_code == 200
    assert init_res.json() == {
        "has_hf_token": False,
        "encryption_configured": True,
        "updated_at": None,
    }

    # Invalid formats rejected with 422 and never echoed
    for bad_input in ("not-hf-token-1234", "hf_short", "hf_invalid space inside"):
        bad_res = client.put("/api/v1/settings/hf-token", headers=headers_a, json={"hf_token": bad_input})
        assert bad_res.status_code in (422,)
        assert bad_input not in bad_res.text

    # Save User A personal token; response never contains plaintext
    put_res = client.put("/api/v1/settings/hf-token", headers=headers_a, json={"hf_token": USER_A_TOKEN_1})
    assert put_res.status_code == 200
    put_data = put_res.json()
    assert put_data["has_hf_token"] is True
    assert put_data["encryption_configured"] is True
    assert put_data["updated_at"] is not None
    assert set(put_data.keys()) == {"has_hf_token", "encryption_configured", "updated_at"}
    assert USER_A_TOKEN_1 not in put_res.text
    assert "priv_tok" not in put_res.text

    # DB holds only encrypted value scoped to User A
    with SessionLocal() as db:
        rows = list(db.scalars(select(UserProviderToken)))
        assert len(rows) == 1
        assert rows[0].user_id == uid_a
        assert rows[0].provider == "huggingface"
        assert rows[0].encrypted_token != USER_A_TOKEN_1
        assert "hf_" not in rows[0].encrypted_token
        assert decrypt_secret(rows[0].encrypted_token, settings_holder["current"]) == USER_A_TOKEN_1

    # GET status never leaks token
    status_a = client.get("/api/v1/settings/hf-token", headers=headers_a)
    assert status_a.status_code == 200
    assert status_a.json()["has_hf_token"] is True
    assert USER_A_TOKEN_1 not in status_a.text

    # User B cannot see or delete User A's token
    status_b = client.get("/api/v1/settings/hf-token", headers=headers_b)
    assert status_b.status_code == 200
    assert status_b.json()["has_hf_token"] is False
    assert client.delete("/api/v1/settings/hf-token", headers=headers_b).status_code == 200
    with SessionLocal() as db:
        assert has_user_hf_token(db, user_id=uid_a) is True
        assert has_user_hf_token(db, user_id=uid_b) is False

    # User A rotates token in-place
    rot_res = client.put("/api/v1/settings/hf-token", headers=headers_a, json={"hf_token": USER_A_TOKEN_2})
    assert rot_res.status_code == 200
    with SessionLocal() as db:
        rows = list(db.scalars(select(UserProviderToken).where(UserProviderToken.user_id == uid_a)))
        assert len(rows) == 1
        assert decrypt_secret(rows[0].encrypted_token, settings_holder["current"]) == USER_A_TOKEN_2

    # User A deletes own token
    del_res = client.delete("/api/v1/settings/hf-token", headers=headers_a)
    assert del_res.status_code == 200
    assert del_res.json()["has_hf_token"] is False
    with SessionLocal() as db:
        assert has_user_hf_token(db, user_id=uid_a) is False

    # Missing server BYOK_ENCRYPTION_KEY fails cleanly with 503
    settings_holder["current"] = settings_holder["current"].model_copy(update={"BYOK_ENCRYPTION_KEY": None})
    no_key_status = client.get("/api/v1/settings/hf-token", headers=headers_a)
    assert no_key_status.status_code == 200
    assert no_key_status.json()["encryption_configured"] is False
    no_key_put = client.put("/api/v1/settings/hf-token", headers=headers_a, json={"hf_token": USER_A_TOKEN_1})
    assert no_key_put.status_code == 503


def test_byok_video_t2v_i2v_ltx_chained_and_budget_bypass_with_mock_providers(tmp_path) -> None:
    client, SessionLocal, recorder, fake_storage, _ = _build_byok_env(tmp_path, byok_key="auto")
    uid_a, token_a = _sync_user(client, "byok-owner@example.com")
    uid_b, token_b = _sync_user(client, "app-default@example.com")
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    # Exhaust app-wide GPU budget (300/300s) and daily video count (1/1)
    with SessionLocal() as db:
        now = datetime.now(timezone.utc)
        record_hf_gpu_seconds_usage(db, category="text_to_video", gpu_seconds=300, now=now)
        lim_row = db.scalar(
            select(SystemSetting).where(SystemSetting.setting_key == "daily_video_generation_limit")
        )
        assert lim_row is not None
        lim_row.value_json = {"limit": 1}
        db.add(
            GenerationJob(
                id=uuid.uuid4(),
                user_id=uid_b,
                job_type="text_to_video",
                status="completed",
                original_prompt="Seed shared quota job",
                uses_personal_hf_token=False,
                settings_json={"duration_seconds": 4, "resolution": "480p"},
                credit_cost=10,
                refunded=False,
                created_at=now,
                updated_at=now,
            )
        )
        db.commit()

    # User B (no personal token) is blocked by app budget
    q_b = client.post(
        "/api/v1/generations/quote",
        headers=headers_b,
        json={"media_type": "video", "duration_seconds": 4, "resolution": "480p"},
    )
    assert q_b.status_code == 200
    assert q_b.json()["quota_available"] is False
    assert q_b.json()["using_personal_hf_token"] is False
    assert client.post(
        "/api/v1/generations/video",
        headers={**headers_b, "Idempotency-Key": "b-blocked"},
        json={"prompt": "Ocean waves", "duration_seconds": 4, "resolution": "480p", "aspect_ratio": "16:9"},
    ).status_code == 429

    # User A saves personal HF token -> bypasses exhausted app GPU budget & daily video cap
    assert client.put("/api/v1/settings/hf-token", headers=headers_a, json={"hf_token": USER_A_TOKEN_1}).status_code == 200

    caps_a = client.get("/api/v1/generations/video/capabilities", headers=headers_a).json()
    assert caps_a["using_personal_hf_token"] is True
    assert caps_a["is_configured"] is True

    i2v_caps_a = client.get("/api/v1/generations/video-i2v/capabilities", headers=headers_a).json()
    assert i2v_caps_a["using_personal_hf_token"] is True

    q_a = client.post(
        "/api/v1/generations/quote",
        headers=headers_a,
        json={"media_type": "video", "duration_seconds": 4, "resolution": "480p"},
    ).json()
    assert q_a["using_personal_hf_token"] is True
    assert q_a["quota_available"] is True

    # 1) Wan T2V 4s (10 credits) -> balance 20 -> 10
    res_t2v = client.post(
        "/api/v1/generations/video",
        headers={**headers_a, "Idempotency-Key": "byok-t2v-1"},
        json={"prompt": "Sunset mountain valley", "engine": "wan", "duration_seconds": 4, "resolution": "480p", "aspect_ratio": "16:9"},
    )
    assert res_t2v.status_code == 202
    assert res_t2v.json()["remaining_balance"] == 10
    job1_id = res_t2v.json()["job"]["id"]
    st1 = client.get(f"/api/v1/generations/{job1_id}/status", headers=headers_a)
    assert st1.status_code == 200
    assert st1.json()["job"]["status"] == "completed"
    assert st1.json()["job"]["settings_json"]["used_personal_hf_token"] is True
    assert USER_A_TOKEN_1 not in st1.text

    # 2) LTX-2.3 2s 512p (8 credits) -> balance 10 -> 2
    res_ltx = client.post(
        "/api/v1/generations/video",
        headers={**headers_a, "Idempotency-Key": "byok-ltx-1"},
        json={"prompt": "Train passing bridge with ambient sound", "engine": "ltx", "duration_seconds": 2, "resolution": "512p", "aspect_ratio": "16:9"},
    )
    assert res_ltx.status_code == 202
    assert res_ltx.json()["remaining_balance"] == 2
    st_ltx = client.get(f"/api/v1/generations/{res_ltx.json()['job']['id']}/status", headers=headers_a)
    assert st_ltx.json()["job"]["status"] == "completed"

    # Boost User A wallet slightly for Wan I2V (10 cr) + chained 6s Wan T2V (15 cr) verification
    with SessionLocal() as db:
        w = db.scalar(select(CreditWallet).where(CreditWallet.user_id == uid_a, CreditWallet.wallet_type == "video"))
        assert w is not None
        w.balance = 30
        db.commit()

    # 3) Wan I2V 4s
    res_i2v = client.post(
        "/api/v1/generations/video-i2v",
        headers={**headers_a, "Idempotency-Key": "byok-i2v-1"},
        files={"image": ("scene.png", make_pil_png(), "image/png")},
        data={
            "prompt": "Clouds drifting across peaks",
            "engine": "wan",
            "duration_seconds": "4",
            "resolution": "480p",
            "confirm_image_rights": "true",
        },
    )
    assert res_i2v.status_code == 202
    st_i2v = client.get(f"/api/v1/generations/{res_i2v.json()['job']['id']}/status", headers=headers_a)
    assert st_i2v.json()["job"]["status"] == "completed"

    # 4) Chained Wan 6s T2V (requires Clip 1 T2V + Clip 2 I2V both using USER_A_TOKEN_1)
    if resolve_ffmpeg_executable():
        res_chain = client.post(
            "/api/v1/generations/video",
            headers={**headers_a, "Idempotency-Key": "byok-chain-6s"},
            json={"prompt": "River winding down canyon", "engine": "wan", "duration_seconds": 6, "resolution": "480p", "aspect_ratio": "16:9"},
        )
        assert res_chain.status_code == 202
        st_chain = client.get(f"/api/v1/generations/{res_chain.json()['job']['id']}/status", headers=headers_a)
        assert st_chain.json()["job"]["status"] == "completed"

    # Every single HF call above MUST have used ONLY USER_A_TOKEN_1 and NEVER APP_HF_TOKEN
    assert recorder.gradio_calls, "Expected mocked Gradio calls"
    assert all(tok == USER_A_TOKEN_1 for _, tok in recorder.gradio_calls)
    assert all(tok == USER_A_TOKEN_1 for _, tok in recorder.http_tokens)
    assert all(tok != APP_HF_TOKEN for _, tok in recorder.gradio_calls)
    assert len(fake_storage.objects) >= 3

    # App GPU budget & daily count stayed completely untouched by BYOK jobs
    with SessionLocal() as db:
        used_gpu, _ = get_hf_gpu_seconds_usage(db)
        assert used_gpu == 300
        bal_b = client.get("/api/v1/credits/balance", headers=headers_b).json()
        assert bal_b["app_daily_usage"]["video_used"] == 1
        assert bal_b["app_daily_usage"]["hf_gpu_seconds_used"] == 300

        # Ensure plaintext token never appears anywhere in jobs or ledger
        for job in db.scalars(select(GenerationJob)):
            assert USER_A_TOKEN_1 not in str(job.settings_json or "")
            assert USER_A_TOKEN_1 not in (job.error_message or "")
        for led in db.scalars(select(CreditLedger)):
            assert USER_A_TOKEN_1 not in led.description

    # Deleting personal token restores standard app token + app quota enforcement
    assert client.delete("/api/v1/settings/hf-token", headers=headers_a).status_code == 200
    assert client.post(
        "/api/v1/generations/quote",
        headers=headers_a,
        json={"media_type": "video", "duration_seconds": 4, "resolution": "480p"},
    ).json()["quota_available"] is False

    # Re-open app limits and confirm User A falls back to APP_HF_TOKEN cleanly when token is removed
    with SessionLocal() as db:
        gpu_row = db.scalar(select(SystemSetting).where(SystemSetting.setting_key == "daily_hf_gpu_seconds_usage"))
        if gpu_row is not None:
            db.delete(gpu_row)
        lim_row = db.scalar(select(SystemSetting).where(SystemSetting.setting_key == "daily_video_generation_limit"))
        lim_row.value_json = {"limit": 15}
        w = db.scalar(select(CreditWallet).where(CreditWallet.user_id == uid_a, CreditWallet.wallet_type == "video"))
        w.balance = 20
        db.commit()

    recorder.http_tokens.clear()
    recorder.gradio_calls.clear()
    res_app = client.post(
        "/api/v1/generations/video",
        headers={**headers_a, "Idempotency-Key": "after-delete-app"},
        json={"prompt": "Wind over wheat fields", "engine": "wan", "duration_seconds": 4, "resolution": "480p", "aspect_ratio": "16:9"},
    )
    assert res_app.status_code == 202
    assert client.get(f"/api/v1/generations/{res_app.json()['job']['id']}/status", headers=headers_a).json()["job"]["status"] == "completed"
    assert all(tok == APP_HF_TOKEN for _, tok in recorder.gradio_calls)
    with SessionLocal() as db:
        used_gpu_after, _ = get_hf_gpu_seconds_usage(db)
        assert used_gpu_after > 0


def test_byok_invalid_token_quota_over_and_no_app_fallback_refund_once(tmp_path) -> None:
    client, SessionLocal, recorder, _, settings_holder = _build_byok_env(tmp_path, byok_key="auto")
    uid, token = _sync_user(client, "byok-failures@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Invalid token (HTTP 401): clear message, exact 1 refund, ZERO fallback to APP_HF_TOKEN
    recorder.invalid_tokens.add(BAD_PERSONAL_TOKEN)
    assert client.put("/api/v1/settings/hf-token", headers=headers, json={"hf_token": BAD_PERSONAL_TOKEN}).status_code == 200

    res_bad = client.post(
        "/api/v1/generations/video",
        headers={**headers, "Idempotency-Key": "bad-token-job"},
        json={"prompt": "Misty waterfall cliffs", "engine": "wan", "duration_seconds": 4, "resolution": "480p", "aspect_ratio": "16:9"},
    )
    assert res_bad.status_code == 202
    job_bad = client.get(f"/api/v1/generations/{res_bad.json()['job']['id']}/status", headers=headers).json()["job"]
    assert job_bad["status"] == "failed"
    assert job_bad["refunded"] is True
    assert "personal Hugging Face token" in (job_bad["error_message"] or "")
    assert BAD_PERSONAL_TOKEN not in (job_bad["error_message"] or "")
    assert client.get("/api/v1/credits/balance", headers=headers).json()["video"]["balance"] == 20
    assert all(tok == BAD_PERSONAL_TOKEN for _, tok in recorder.http_tokens)
    assert not any(tok == APP_HF_TOKEN for _, tok in recorder.http_tokens)
    assert len(recorder.gradio_calls) == 0

    # 2. Personal ZeroGPU quota exceeded (embedding secret token): clear message, scrubbed, 1 refund, NO fallback
    recorder.http_tokens.clear()
    recorder.gradio_calls.clear()
    recorder.gradio_quota_tokens.add(QUOTA_PERSONAL_TOKEN)
    assert client.put("/api/v1/settings/hf-token", headers=headers, json={"hf_token": QUOTA_PERSONAL_TOKEN}).status_code == 200

    res_q = client.post(
        "/api/v1/generations/video",
        headers={**headers, "Idempotency-Key": "quota-token-job"},
        json={"prompt": "Night lanterns river", "engine": "wan", "duration_seconds": 4, "resolution": "480p", "aspect_ratio": "16:9"},
    )
    assert res_q.status_code == 202
    job_q = client.get(f"/api/v1/generations/{res_q.json()['job']['id']}/status", headers=headers).json()["job"]
    assert job_q["status"] == "failed"
    assert job_q["refunded"] is True
    assert "personal Hugging Face ZeroGPU quota is exhausted" in (job_q["error_message"] or "")
    assert QUOTA_PERSONAL_TOKEN not in (job_q["error_message"] or "")
    assert client.get("/api/v1/credits/balance", headers=headers).json()["video"]["balance"] == 20
    assert all(tok == QUOTA_PERSONAL_TOKEN for _, tok in recorder.gradio_calls)
    assert not any(tok == APP_HF_TOKEN for _, tok in recorder.gradio_calls)
    with SessionLocal() as db:
        used_gpu, _ = get_hf_gpu_seconds_usage(db)
        assert used_gpu == 0
        refunds = list(
            db.scalars(
                select(CreditLedger).where(
                    CreditLedger.user_id == uid,
                    CreditLedger.entry_type == "refund",
                )
            )
        )
        assert len(refunds) == 2

    # 3. Corrupted / rotated key fails cleanly at submit BEFORE charging credits
    recorder.gradio_quota_tokens.clear()
    assert client.put("/api/v1/settings/hf-token", headers=headers, json={"hf_token": USER_A_TOKEN_1}).status_code == 200
    settings_holder["current"] = settings_holder["current"].model_copy(
        update={"BYOK_ENCRYPTION_KEY": Fernet.generate_key().decode("ascii")}
    )
    res_rot = client.post(
        "/api/v1/generations/video",
        headers={**headers, "Idempotency-Key": "rotated-key-submit"},
        json={"prompt": "Golden wheat meadow", "engine": "wan", "duration_seconds": 4, "resolution": "480p", "aspect_ratio": "16:9"},
    )
    assert res_rot.status_code == 422
    assert "could not be decrypted" in res_rot.json()["detail"].lower()
    assert client.get("/api/v1/credits/balance", headers=headers).json()["video"]["balance"] == 20

    # 4. Token deleted while queued fails worker & refunds once WITHOUT falling back to app token
    settings_holder["current"] = settings_holder["current"].model_copy(
        update={"BYOK_ENCRYPTION_KEY": Fernet.generate_key().decode("ascii")}
    )
    assert client.put("/api/v1/settings/hf-token", headers=headers, json={"hf_token": USER_A_TOKEN_1}).status_code == 200
    with SessionLocal() as db:
        w = db.scalar(select(CreditWallet).where(CreditWallet.user_id == uid, CreditWallet.wallet_type == "video"))
        w.balance -= 10
        queued_job = GenerationJob(
            id=uuid.uuid4(),
            user_id=uid,
            job_type="text_to_video",
            status="waiting_in_queue",
            original_prompt="Queued then token deleted",
            normalized_prompt="Queued then token deleted",
            uses_personal_hf_token=True,
            settings_json={"engine": "wan", "duration_seconds": 4, "resolution": "480p", "aspect_ratio": "16:9"},
            credit_cost=10,
            refunded=False,
        )
        db.add(queued_job)
        db.commit()
        queued_id = queued_job.id

    assert client.delete("/api/v1/settings/hf-token", headers=headers).status_code == 200
    recorder.http_tokens.clear()
    recorder.gradio_calls.clear()
    process_video_generation_job(
        queued_id,
        session_factory=SessionLocal,
        video_provider=HuggingFaceWanVideoProvider(
            settings_holder["current"],
            http_client=recorder.build_http_client(),
            gradio_client_factory=recorder.gradio_factory,
        ),
        storage_service=FakeStorageService(),
        settings=settings_holder["current"],
    )
    st_del = client.get(f"/api/v1/generations/{queued_id}/status", headers=headers).json()["job"]
    assert st_del["status"] == "failed"
    assert st_del["refunded"] is True
    assert client.get("/api/v1/credits/balance", headers=headers).json()["video"]["balance"] == 20
    assert len(recorder.http_tokens) == 0
    assert len(recorder.gradio_calls) == 0

    # 5. Chained 6s Clip-2 failure on personal quota refunds 100% credits and never falls back to app token
    if resolve_ffmpeg_executable():
        assert client.put("/api/v1/settings/hf-token", headers=headers, json={"hf_token": USER_A_TOKEN_1}).status_code == 200
        recorder.fail_on_i2v_space_quota = True
        recorder.http_tokens.clear()
        recorder.gradio_calls.clear()
        res_chain_fail = client.post(
            "/api/v1/generations/video",
            headers={**headers, "Idempotency-Key": "byok-chain-clip2-quota"},
            json={"prompt": "River valley", "engine": "wan", "duration_seconds": 6, "resolution": "480p", "aspect_ratio": "16:9"},
        )
        assert res_chain_fail.status_code == 202
        st_cf = client.get(f"/api/v1/generations/{res_chain_fail.json()['job']['id']}/status", headers=headers).json()["job"]
        assert st_cf["status"] == "failed"
        assert st_cf["refunded"] is True
        assert client.get("/api/v1/credits/balance", headers=headers).json()["video"]["balance"] == 20
        assert all(tok == USER_A_TOKEN_1 for _, tok in recorder.gradio_calls)
        assert not any(tok == APP_HF_TOKEN for _, tok in recorder.gradio_calls)
        with SessionLocal() as db:
            used_gpu_c2, _ = get_hf_gpu_seconds_usage(db)
            assert used_gpu_c2 == 0


def test_byok_works_even_when_app_hf_token_is_unset(tmp_path) -> None:
    client, _, recorder, _, _ = _build_byok_env(tmp_path, hf_token=None, byok_key="auto")
    _, token = _sync_user(client, "no-server-hf@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    # Without app token or personal token: not configured (503 on submit)
    caps_before = client.get("/api/v1/generations/video/capabilities", headers=headers).json()
    assert caps_before["is_configured"] is False
    assert caps_before["ltx"]["is_configured"] is False
    assert client.post(
        "/api/v1/generations/video",
        headers={**headers, "Idempotency-Key": "no-hf-submit"},
        json={"prompt": "Desert stars night", "engine": "wan", "duration_seconds": 4, "resolution": "480p", "aspect_ratio": "16:9"},
    ).status_code == 503

    # With personal token saved: Video Studio becomes configured exclusively for this user
    assert client.put("/api/v1/settings/hf-token", headers=headers, json={"hf_token": USER_B_TOKEN}).status_code == 200
    caps_after = client.get("/api/v1/generations/video/capabilities", headers=headers).json()
    assert caps_after["is_configured"] is True
    assert caps_after["ltx"]["is_configured"] is True
    assert caps_after["using_personal_hf_token"] is True

    res = client.post(
        "/api/v1/generations/video",
        headers={**headers, "Idempotency-Key": "with-personal-no-app"},
        json={"prompt": "Desert stars night", "engine": "ltx", "duration_seconds": 2, "resolution": "512p", "aspect_ratio": "16:9"},
    )
    assert res.status_code == 202
    assert client.get(f"/api/v1/generations/{res.json()['job']['id']}/status", headers=headers).json()["job"]["status"] == "completed"
    assert all(tok == USER_B_TOKEN for _, tok in recorder.gradio_calls)


def test_byok_settings_rate_limit_enforced(tmp_path) -> None:
    client, _, _, _, _ = _build_byok_env(tmp_path, byok_key="auto")
    _, token = _sync_user(client, "settings-burst@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    for _ in range(20):
        res = client.put("/api/v1/settings/hf-token", headers=headers, json={"hf_token": USER_A_TOKEN_1})
        assert res.status_code == 200

    limited = client.put("/api/v1/settings/hf-token", headers=headers, json={"hf_token": USER_A_TOKEN_1})
    assert limited.status_code == 429
    assert "Retry-After" in limited.headers
