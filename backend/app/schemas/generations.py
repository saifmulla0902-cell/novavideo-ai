import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import UTCDatetime


class ImageCapabilitiesResponse(BaseModel):
    provider_name: str
    model_id: str
    is_configured: bool
    provider_message: str
    supported_aspect_ratios: list[str]
    supported_qualities: list[str]
    supports_negative_prompt: bool
    max_prompt_length: int
    storage_used_bytes: int
    storage_cap_bytes: int


class ImageEditCapabilitiesResponse(BaseModel):
    provider_name: str
    model_id: str
    vision_safety_model: str
    is_configured: bool
    provider_message: str
    supported_aspect_ratios: list[str]
    supported_input_mime_types: list[str]
    max_input_bytes: int
    max_input_dimension: int
    max_prompt_length: int
    credit_cost: int
    cf_neurons_used: int
    cf_neurons_limit: int
    storage_used_bytes: int
    storage_cap_bytes: int


class VideoEngineCapabilitiesOut(BaseModel):
    engine: Literal["wan", "ltx"]
    display_name: str
    provider_name: str
    model_id: str
    is_configured: bool
    provider_message: str
    supported_durations: list[int]
    supported_resolutions: list[str]
    resolution_labels: dict[str, str] = {}
    supported_aspect_ratios: list[str]
    aspect_ratios_by_resolution: dict[str, list[str]] | None = None
    supports_image_to_video: bool
    supports_negative_prompt: bool
    supports_audio: bool = False
    supports_steps: bool = True
    supports_guidance: bool = True
    max_prompt_length: int
    estimated_gpu_seconds: int
    gpu_seconds_by_resolution: dict[str, int] = {}
    credit_cost_by_resolution: dict[str, int] = {}
    gpu_seconds_by_duration: dict[str, dict[str, int]] = {}
    credit_costs_by_duration: dict[str, dict[str, int]] = {}


class VideoCapabilitiesResponse(BaseModel):
    provider_name: str
    model_id: str
    is_configured: bool
    provider_message: str
    supported_durations: list[int]
    supported_resolutions: list[str]
    supported_aspect_ratios: list[str]
    supports_image_to_video: bool
    supports_negative_prompt: bool
    max_prompt_length: int
    estimated_gpu_seconds: int
    daily_video_used: int
    daily_video_limit: int
    hf_gpu_seconds_used: int = 0
    hf_gpu_seconds_limit: int = 300
    default_steps: int = 4
    max_steps: int = 8
    default_guidance_scale: float = 1.0
    default_guidance_scale_2: float = 1.0
    storage_used_bytes: int
    storage_cap_bytes: int
    ltx: VideoEngineCapabilitiesOut | None = None
    using_personal_hf_token: bool = False


class VideoI2VCapabilitiesResponse(BaseModel):
    provider_name: str
    model_id: str
    vision_safety_model: str
    is_configured: bool
    provider_message: str
    supported_durations: list[int]
    supported_resolutions: list[str]
    supported_input_mime_types: list[str]
    max_input_bytes: int
    supports_negative_prompt: bool
    max_prompt_length: int
    estimated_gpu_seconds: int
    credit_cost: int
    daily_video_used: int
    daily_video_limit: int
    hf_gpu_seconds_used: int
    hf_gpu_seconds_limit: int
    default_steps: int = 4
    max_steps: int = 8
    default_guidance_scale: float = 1.0
    default_guidance_scale_2: float = 1.0
    cf_neurons_used: int
    cf_neurons_limit: int
    storage_used_bytes: int
    storage_cap_bytes: int
    ltx: VideoEngineCapabilitiesOut | None = None
    using_personal_hf_token: bool = False


class ImageGenerationRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=1500)
    quality: Literal["standard", "high_quality"] = "standard"
    aspect_ratio: str = "1:1"
    project_id: uuid.UUID | None = None
    seed: int | None = Field(default=None, ge=0, le=2147483647)


class VideoGenerationRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=1500)
    enhanced_prompt: str | None = Field(default=None, max_length=1500)
    negative_prompt: str | None = Field(default=None, max_length=1000)
    engine: Literal["wan", "ltx"] = "wan"
    duration_seconds: int = 4
    resolution: str = "480p"
    aspect_ratio: str = "16:9"
    steps: int = Field(default=4, ge=4, le=8)
    guidance_scale: float = Field(default=1.0, ge=1.0, le=5.0)
    guidance_scale_2: float | None = Field(default=None, ge=1.0, le=5.0)
    project_id: uuid.UUID | None = None


class MediaAssetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    job_id: uuid.UUID | None
    project_id: uuid.UUID | None
    media_type: str
    storage_bucket: str
    storage_path: str
    mime_type: str
    file_size_bytes: int
    width: int | None
    height: int | None
    duration_seconds: float | None
    aspect_ratio: str | None
    prompt_snapshot: str
    settings_snapshot: dict
    is_reported: bool
    report_reason: str | None
    created_at: UTCDatetime
    preview_url: str | None = None
    preview_error: str | None = None


class GenerationJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID | None
    job_type: str
    status: str
    status_label: str
    original_prompt: str
    normalized_prompt: str | None
    negative_prompt: str | None = None
    detected_language: str | None
    provider_name: str | None
    model_name: str | None
    settings_json: dict
    credit_cost: int
    refunded: bool
    error_message: str | None
    duration_ms: int | None
    started_at: UTCDatetime | None
    completed_at: UTCDatetime | None
    created_at: UTCDatetime
    updated_at: UTCDatetime
    media: MediaAssetOut | None = None


class GenerationCreateResponse(BaseModel):
    job: GenerationJobOut
    remaining_balance: int
    replayed: bool


class GenerationStatusResponse(BaseModel):
    job: GenerationJobOut


class GenerationListResponse(BaseModel):
    items: list[GenerationJobOut]
    total: int
    limit: int
    offset: int


class MediaListResponse(BaseModel):
    items: list[MediaAssetOut]
    total: int
    limit: int
    offset: int
    storage_used_bytes: int
    storage_cap_bytes: int


class MediaDownloadResponse(BaseModel):
    media_id: uuid.UUID
    download_url: str
    filename: str
    mime_type: str
    expires_at: UTCDatetime


class MediaDeleteResponse(BaseModel):
    deleted_id: uuid.UUID
    storage_used_bytes: int


class MediaReportRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=500)
