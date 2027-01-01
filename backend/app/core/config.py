import json
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    """Application settings loaded from environment variables or backend/.env."""

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "NovaVideo AI API"
    APP_ENV: str = "development"
    APP_VERSION: str = "0.1.0"
    API_V1_PREFIX: str = "/api/v1"
    FRONTEND_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"

    DATABASE_URL: str | None = None
    SUPABASE_URL: str | None = None
    SUPABASE_PUBLISHABLE_KEY: str | None = None
    SUPABASE_SECRET_KEY: str | None = None
    SUPABASE_ANON_KEY: str | None = None
    SUPABASE_SERVICE_ROLE_KEY: str | None = None
    SUPABASE_JWT_SECRET: str | None = None
    SUPABASE_STORAGE_BUCKET: str = "novavideo-private"

    CLOUDFLARE_ACCOUNT_ID: str | None = None
    CLOUDFLARE_API_TOKEN: str | None = None
    CLOUDFLARE_IMAGE_MODEL: str = "@cf/black-forest-labs/flux-1-schnell"
    CLOUDFLARE_IMAGE_EDIT_MODEL: str = "@cf/black-forest-labs/flux-2-klein-4b"
    CLOUDFLARE_TEXT_MODEL: str = "@cf/meta/llama-3.1-8b-instruct-fast"
    CLOUDFLARE_MODERATION_MODEL: str = "@cf/meta/llama-guard-3-8b"
    CLOUDFLARE_VISION_MODEL: str = "@cf/meta/llama-3.2-11b-vision-instruct"

    HF_TOKEN: str | None = None
    HF_VIDEO_SPACE: str | None = None
    HF_I2V_SPACE: str = "zerogpu-aoti/wan2-2-fp8da-aoti-faster"
    HF_LTX_VIDEO_SPACE: str = "Upsampler/ltx-video"
    HF_VIDEO_TIMEOUT_SECONDS: int = 300
    BYOK_ENCRYPTION_KEY: str | None = None

    @property
    def cors_origins(self) -> list[str]:
        raw = self.FRONTEND_ORIGINS.strip()
        if not raw:
            return []
        if raw.startswith("["):
            parsed = json.loads(raw)
            return [str(item).strip() for item in parsed if str(item).strip()]
        return [origin.strip() for origin in raw.split(",") if origin.strip()]

    @property
    def effective_database_url(self) -> str | None:
        if not self.DATABASE_URL:
            return None
        url = self.DATABASE_URL.strip()
        if url.startswith("postgres://"):
            return url.replace("postgres://", "postgresql+psycopg://", 1)
        if url.startswith("postgresql://"):
            return url.replace("postgresql://", "postgresql+psycopg://", 1)
        return url

    @property
    def effective_supabase_url(self) -> str | None:
        if not self.SUPABASE_URL:
            return None
        cleaned = self.SUPABASE_URL.strip().rstrip("/")
        return cleaned or None

    @property
    def effective_supabase_publishable_key(self) -> str | None:
        for val in (self.SUPABASE_PUBLISHABLE_KEY, self.SUPABASE_ANON_KEY):
            if val and val.strip():
                return val.strip()
        return None

    @property
    def effective_supabase_secret_key(self) -> str | None:
        for val in (self.SUPABASE_SECRET_KEY, self.SUPABASE_SERVICE_ROLE_KEY):
            if val and val.strip():
                return val.strip()
        return None

    @property
    def has_database(self) -> bool:
        return bool(self.effective_database_url)

    @property
    def has_supabase_auth(self) -> bool:
        return bool(
            self.effective_supabase_url
            and (self.effective_supabase_publishable_key or self.SUPABASE_JWT_SECRET)
        )

    @property
    def has_image_provider(self) -> bool:
        return bool(
            self.CLOUDFLARE_ACCOUNT_ID
            and self.CLOUDFLARE_ACCOUNT_ID.strip()
            and self.CLOUDFLARE_API_TOKEN
            and self.CLOUDFLARE_API_TOKEN.strip()
        )

    @property
    def has_video_provider(self) -> bool:
        has_space = bool(
            (self.HF_VIDEO_SPACE and self.HF_VIDEO_SPACE.strip())
            or (self.HF_LTX_VIDEO_SPACE and self.HF_LTX_VIDEO_SPACE.strip())
        )
        return bool(self.HF_TOKEN and self.HF_TOKEN.strip() and has_space)

    @property
    def has_byok_encryption(self) -> bool:
        return bool(self.BYOK_ENCRYPTION_KEY and len(self.BYOK_ENCRYPTION_KEY.strip()) >= 16)


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
