import uuid
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import UTCDatetime
from app.schemas.credits import CreditLedgerEntryOut, PricingItemOut


class AdminProviderStatusOut(BaseModel):
    kind: Literal["image", "video", "storage"]
    provider_name: str
    model_or_target: str
    is_configured: bool
    status_label: str
    detail: str
    completed_jobs: int
    failed_jobs: int
    avg_duration_ms: int | None = None


class AdminOverviewResponse(BaseModel):
    total_users: int
    total_generations: int
    completed_jobs: int
    failed_jobs: int
    cancelled_jobs: int
    active_jobs: int
    total_media_assets: int
    total_images: int
    total_videos: int
    total_storage_used_bytes: int
    storage_budget_bytes: int
    per_user_storage_cap_bytes: int
    daily_image_used: int
    daily_image_limit: int
    daily_video_used: int
    daily_video_limit: int
    daily_cf_neurons_used: int = 0
    daily_cf_neuron_limit: int = 9500
    daily_hf_gpu_seconds_used: int = 0
    daily_hf_gpu_seconds_limit: int = 300
    video_worker_busy: bool
    providers: list[AdminProviderStatusOut]


class AdminUserRowOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str | None
    avatar_url: str | None
    auth_provider: str
    roles: list[str]
    video_balance: int
    video_daily_allowance: int
    image_balance: int
    image_daily_allowance: int
    storage_used_bytes: int
    total_jobs: int
    last_login_at: UTCDatetime
    created_at: UTCDatetime


class AdminUserListResponse(BaseModel):
    items: list[AdminUserRowOut]
    total: int
    limit: int
    offset: int


class AdminJobRowOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    user_email: str
    user_full_name: str | None
    job_type: str
    status: str
    original_prompt: str
    normalized_prompt: str | None
    detected_language: str | None
    provider_name: str | None
    model_name: str | None
    credit_cost: int
    refunded: bool
    error_message: str | None
    duration_ms: int | None
    created_at: UTCDatetime
    completed_at: UTCDatetime | None


class AdminJobListResponse(BaseModel):
    items: list[AdminJobRowOut]
    total: int
    limit: int
    offset: int


class AdminCreditAdjustRequest(BaseModel):
    wallet_type: Literal["video", "image"]
    amount_delta: int = Field(ge=-1000, le=1000)
    reason: str = Field(min_length=3, max_length=250)

    @field_validator("amount_delta")
    @classmethod
    def reject_zero_delta(cls, value: int) -> int:
        if value == 0:
            raise ValueError("amount_delta cannot be zero.")
        return value

    @field_validator("reason")
    @classmethod
    def strip_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("Adjustment reason must be at least 3 characters.")
        return cleaned


class AdminCreditAdjustResponse(BaseModel):
    user_id: uuid.UUID
    wallet_type: Literal["video", "image"]
    amount_delta: int
    balance_after: int
    ledger_entry: CreditLedgerEntryOut


class AdminSystemLimitsOut(BaseModel):
    daily_image_generation_limit: int
    daily_video_generation_limit: int
    daily_cf_neuron_limit: int = 9500
    daily_cf_neurons_used: int = 0
    daily_hf_gpu_seconds_limit: int = 300
    daily_hf_gpu_seconds_used: int = 0
    per_user_storage_cap_bytes: int


class AdminSettingsResponse(BaseModel):
    pricing: list[PricingItemOut]
    limits: AdminSystemLimitsOut


class AdminPricingUpdateRequest(BaseModel):
    credit_cost: int | None = Field(default=None, ge=0, le=500)
    is_active: bool | None = None


class AdminLimitsUpdateRequest(BaseModel):
    daily_image_generation_limit: int | None = Field(default=None, ge=0, le=10000)
    daily_video_generation_limit: int | None = Field(default=None, ge=0, le=1000)
    daily_cf_neuron_limit: int | None = Field(default=None, ge=0, le=10000)
    daily_hf_gpu_seconds_limit: int | None = Field(default=None, ge=0, le=3600)
    per_user_storage_cap_bytes: int | None = Field(
        default=None,
        ge=1_048_576,
        le=1_073_741_824,
    )


class AdminJobRefundResponse(BaseModel):
    job_id: uuid.UUID
    status: str
    refund_applied: bool
    user_balance_after: int
