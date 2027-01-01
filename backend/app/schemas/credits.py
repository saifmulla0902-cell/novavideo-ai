import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.auth import WalletOut
from app.schemas.common import UTCDatetime


class AppDailyUsageOut(BaseModel):
    image_used: int
    image_limit: int
    video_used: int
    video_limit: int
    cf_neurons_used: int = 0
    cf_neurons_limit: int = 9500
    hf_gpu_seconds_used: int = 0
    hf_gpu_seconds_limit: int = 300


class CreditsBalanceResponse(BaseModel):
    video: WalletOut
    image: WalletOut
    app_daily_usage: AppDailyUsageOut


class CreditLedgerEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    wallet_type: str
    entry_type: str
    amount_delta: int
    balance_after: int
    job_id: uuid.UUID | None
    description: str
    created_at: UTCDatetime


class CreditHistoryResponse(BaseModel):
    items: list[CreditLedgerEntryOut]
    total: int
    limit: int
    offset: int


class PricingItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    setting_key: str
    media_type: str
    credit_cost: int
    spec_json: dict
    is_active: bool


class PricingListResponse(BaseModel):
    video: list[PricingItemOut]
    image: list[PricingItemOut]
    daily_allowances: dict[str, int]


class QuoteRequest(BaseModel):
    media_type: Literal["image", "video"]
    quality: Literal["standard", "high_quality", "standard_editing"] | None = None
    aspect_ratio: str | None = None
    duration_seconds: Literal[2, 3, 4, 6, 8] | None = None
    resolution: Literal["480p", "512p", "720p", "1024p_upscaled"] | None = None
    engine: Literal["wan", "ltx"] = "wan"
    job_type: Literal["text_to_video", "image_to_video"] | None = None
    steps: int | None = Field(default=None, ge=4, le=8)


class QuoteResponse(BaseModel):
    wallet_type: Literal["image", "video"]
    pricing_key: str
    credit_cost: int
    current_balance: int
    balance_after: int
    can_afford: bool
    quota_available: bool
    reason: str | None = None
    daily_used: int
    daily_limit: int
    cf_neurons_used: int = 0
    cf_neurons_limit: int = 9500
    hf_gpu_seconds_used: int = 0
    hf_gpu_seconds_limit: int = 300
    using_personal_hf_token: bool = False
