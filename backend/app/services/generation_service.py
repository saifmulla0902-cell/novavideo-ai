from collections.abc import Callable
from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path
import tempfile
import threading
import time
import uuid

from fastapi import Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.crypto import BYOKCryptoError, BYOKNotConfiguredError, redact_hf_tokens
from app.services.byok_service import get_user_decrypted_hf_token, has_user_hf_token
from app.db.models import (
    CreditWallet,
    GenerationJob,
    MediaAsset,
    PricingSetting,
    Profile,
    Project,
    SystemSetting,
)
from app.db.session import _get_session_factory
from app.providers.base import (
    MAX_UPLOAD_IMAGE_BYTES,
    ImageEditInput,
    ImageGenerationInput,
    ImageProvider,
    ProviderError,
    ProviderExecutionError,
    ProviderNotConfiguredError,
    ProviderQuotaError,
    VideoGenerationInput,
    VideoGenerationOutput,
    VideoProvider,
    VisionSafetyResult,
    prepare_uploaded_image_for_edit,
    prepare_uploaded_image_for_video,
)
from app.providers.cloudflare import FLUX2_KLEIN_DIMENSIONS, CloudflareImageProvider
from app.providers.huggingface import (
    LTX_ESTIMATED_GPU_SECONDS,
    LTX_RESOLUTION_DIMENSIONS,
    HuggingFaceLTXVideoProvider,
    HuggingFaceWanI2VProvider,
    HuggingFaceWanVideoProvider,
    estimate_ltx_gpu_seconds,
    predict_ltx_aspect_ratio_from_dims,
)
from app.schemas.credits import QuoteRequest
from app.schemas.generations import (
    GenerationCreateResponse,
    GenerationJobOut,
    GenerationListResponse,
    GenerationStatusResponse,
    ImageCapabilitiesResponse,
    ImageEditCapabilitiesResponse,
    ImageGenerationRequest,
    MediaAssetOut,
    MediaDeleteResponse,
    MediaDownloadResponse,
    MediaListResponse,
    VideoCapabilitiesResponse,
    VideoEngineCapabilitiesOut,
    VideoGenerationRequest,
    VideoI2VCapabilitiesResponse,
)
from app.services.credit_service import (
    CF_NEURON_COSTS,
    HF_GPU_SECONDS_ESTIMATE,
    IMAGE_JOB_TYPES,
    QUOTA_EXCEEDED_MESSAGE,
    VIDEO_JOB_TYPES,
    _hf_gpu_seconds_for_quote,
    check_cf_neuron_quota,
    ensure_missing_default_pricing,
    get_cf_neuron_limit,
    get_cf_neuron_usage,
    get_credit_balances,
    quote_generation,
    record_cf_neuron_usage,
    record_hf_gpu_seconds_usage,
    refund_failed_job,
    reserve_generation_credits,
)
from app.services.moderation_service import (
    enforce_prompt_safety,
    enforce_uploaded_image_and_edit_safety,
)
from app.services.prompt_service import (
    NormalizedPromptResult,
    clean_prompt_text,
    normalize_prompt,
)
from app.services.storage_service import (
    StorageCapExceededError,
    StorageError,
    StorageService,
    SupabaseStorageService,
)
from app.services.video_concat_service import (
    extract_last_frame_png,
    is_ffmpeg_available,
    join_mp4_clips,
)

logger = logging.getLogger(__name__)

DEFAULT_PER_USER_STORAGE_CAP_BYTES = 52_428_800  # 50 MB
IMAGE_JOB_TIMEOUT_SECONDS = 180
VIDEO_JOB_TIMEOUT_SECONDS = 360
VIDEO_CHAINED_JOB_TIMEOUT_SECONDS = 540
VIDEO_QUEUE_WAIT_SECONDS = 300
IN_FLIGHT_STATUSES = ("preparing_prompt", "waiting_in_queue", "generating", "saving")

# Guarantees at most ONE active video provider call to Hugging Face ZeroGPU at a time.
_VIDEO_PROVIDER_LOCK = threading.Lock()

STATUS_LABELS: dict[str, str] = {
    "preparing_prompt": "Preparing prompt",
    "waiting_in_queue": "Waiting in queue",
    "generating": "Generating",
    "saving": "Saving",
    "completed": "Completed",
    "failed": "Failed",
    "cancelled": "Cancelled",
}


def get_image_provider(settings: Settings = Depends(get_settings)) -> ImageProvider:
    return CloudflareImageProvider(settings)


def get_video_provider(settings: Settings = Depends(get_settings)) -> VideoProvider:
    return HuggingFaceWanVideoProvider(settings)


def get_video_i2v_provider(settings: Settings = Depends(get_settings)) -> VideoProvider:
    return HuggingFaceWanI2VProvider(settings)


def get_ltx_video_provider(settings: Settings = Depends(get_settings)) -> VideoProvider:
    return HuggingFaceLTXVideoProvider(settings)


def get_prompt_assistant(settings: Settings = Depends(get_settings)) -> ImageProvider:
    return CloudflareImageProvider(settings)


def get_storage_service(settings: Settings = Depends(get_settings)) -> StorageService:
    return SupabaseStorageService(settings)


def get_session_factory(
    settings: Settings = Depends(get_settings),
) -> sessionmaker[Session]:
    return _get_session_factory(settings.DATABASE_URL)


def _to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def get_per_user_storage_cap_bytes(db: Session) -> int:
    row = db.scalar(
        select(SystemSetting).where(
            SystemSetting.setting_key == "per_user_storage_cap_bytes"
        )
    )
    if row is not None and isinstance(row.value_json, dict) and "limit_bytes" in row.value_json:
        return max(1, int(row.value_json["limit_bytes"]))
    return DEFAULT_PER_USER_STORAGE_CAP_BYTES


def get_image_capabilities(
    db: Session,
    user_id: uuid.UUID,
    image_provider: ImageProvider,
) -> ImageCapabilitiesResponse:
    caps = image_provider.capabilities()
    configured = image_provider.is_configured()
    profile = db.scalar(select(Profile).where(Profile.id == user_id))
    used_bytes = int(profile.storage_used_bytes if profile else 0)
    cap_bytes = get_per_user_storage_cap_bytes(db)

    return ImageCapabilitiesResponse(
        provider_name=caps.provider_name,
        model_id=caps.model_id,
        is_configured=configured,
        provider_message=(
            "Cloudflare Workers AI FLUX.1 schnell (1:1) & FLUX.2 klein (16:9, 9:16, 4:3, 3:4, 3:2, 2:3) are ready."
            if configured
            else "AI generation provider is not configured yet."
        ),
        supported_aspect_ratios=list(caps.supported_aspect_ratios),
        supported_qualities=list(caps.supported_qualities),
        supports_negative_prompt=caps.supports_negative_prompt,
        max_prompt_length=caps.max_prompt_length,
        storage_used_bytes=used_bytes,
        storage_cap_bytes=cap_bytes,
    )


def _provider_configured_for_user(
    provider: VideoProvider | None,
    *,
    has_personal_token: bool,
) -> bool:
    if provider is None:
        return False
    if has_personal_token:
        has_space = getattr(provider, "has_space_configured", None)
        if callable(has_space):
            return bool(has_space())
    return provider.is_configured()


def _bind_hf_token_for_job(
    provider: VideoProvider | None,
    *,
    personal_hf_token: str | None,
    requires_personal: bool,
) -> VideoProvider | None:
    if provider is None:
        return None
    if not requires_personal:
        return provider
    if not personal_hf_token:
        raise ProviderExecutionError(
            "Personal Hugging Face token was removed or unavailable before processing. Reserved credits were refunded."
        )
    binder = getattr(provider, "with_hf_token", None)
    if callable(binder):
        return binder(personal_hf_token, is_personal=True)
    return provider


def _resolve_personal_hf_token_for_submit(
    db: Session,
    *,
    user_id: uuid.UUID,
    settings: Settings | None = None,
) -> str | None:
    resolved_settings = settings or get_settings()
    try:
        return get_user_decrypted_hf_token(db, user_id=user_id, settings=resolved_settings)
    except BYOKNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Personal Hugging Face token encryption is not configured on the server. "
                "No credits were charged."
            ),
        ) from exc
    except BYOKCryptoError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "Saved personal Hugging Face token could not be decrypted. "
                "Please delete and re-save it in Settings. No credits were charged."
            ),
        ) from exc


def _supported_video_durations(
    video_provider: VideoProvider,
    video_i2v_provider: VideoProvider | None,
    *,
    has_personal_token: bool = False,
) -> list[int]:
    durations = list(video_provider.capabilities().supported_durations)
    if (
        video_provider.supports_clip_chaining()
        and _provider_configured_for_user(
            video_i2v_provider, has_personal_token=has_personal_token
        )
        and video_i2v_provider is not None
        and video_i2v_provider.supports_clip_chaining()
        and is_ffmpeg_available()
    ):
        for ext_dur in (6, 8):
            if ext_dur not in durations:
                durations.append(ext_dur)
    return durations


def _supported_i2v_durations(
    video_i2v_provider: VideoProvider,
    *,
    has_personal_token: bool = False,
) -> list[int]:
    durations = list(video_i2v_provider.i2v_capabilities().supported_durations)
    if (
        _provider_configured_for_user(
            video_i2v_provider, has_personal_token=has_personal_token
        )
        and video_i2v_provider.supports_clip_chaining()
        and is_ffmpeg_available()
    ):
        for ext_dur in (6, 8):
            if ext_dur not in durations:
                durations.append(ext_dur)
    return durations


LTX_RESOLUTION_LABELS: dict[str, str] = {
    "512p": "480p / 512p (Audio)",
    "720p": "720p (Audio)",
    "1024p_upscaled": "1024p (Upscaled · Audio)",
}


def _build_ltx_engine_capabilities(
    db: Session,
    ltx_video_provider: VideoProvider | None,
    *,
    is_i2v: bool = False,
    vision_configured: bool = True,
    has_personal_token: bool = False,
) -> VideoEngineCapabilitiesOut | None:
    if ltx_video_provider is None:
        return None
    caps = ltx_video_provider.i2v_capabilities() if is_i2v else ltx_video_provider.capabilities()
    configured = _provider_configured_for_user(
        ltx_video_provider, has_personal_token=has_personal_token
    ) and (vision_configured if is_i2v else True)
    ltx_keys = [
        f"video_{dur}s_{res}_audio"
        for dur in (2, 3, 4)
        for res in ("512p", "720p", "1024p_upscaled")
    ]
    ensure_missing_default_pricing(db)
    rows = {
        row.setting_key: row
        for row in db.scalars(
            select(PricingSetting).where(
                PricingSetting.setting_key.in_(ltx_keys),
                PricingSetting.is_active.is_(True),
            )
        )
    }
    credit_costs_by_duration: dict[str, dict[str, int]] = {}
    gpu_seconds_by_duration: dict[str, dict[str, int]] = {}
    for dur in caps.supported_durations:
        res_costs: dict[str, int] = {}
        res_gpus: dict[str, int] = {}
        for res_key in ("512p", "720p", "1024p_upscaled"):
            pricing_row = rows.get(f"video_{dur}s_{res_key}_audio")
            if pricing_row is not None:
                res_costs[res_key] = int(pricing_row.credit_cost)
            res_gpus[res_key] = estimate_ltx_gpu_seconds(dur, res_key)
        credit_costs_by_duration[str(dur)] = res_costs
        gpu_seconds_by_duration[str(dur)] = res_gpus

    cost_map: dict[str, int] = dict(credit_costs_by_duration.get("4", {}))

    if configured:
        msg = (
            f"Hugging Face ZeroGPU Space ({caps.model_id}) with native audio "
            "(2s/3s/4s & 512p/720p/1024p) is ready."
        )
    elif is_i2v and not vision_configured:
        msg = "Uploaded image safety check is unavailable. Configure Cloudflare vision safety first."
    else:
        msg = "LTX-2.3 Video Space is not configured yet (HF_TOKEN / HF_LTX_VIDEO_SPACE)."

    return VideoEngineCapabilitiesOut(
        engine="ltx",
        display_name="LTX-2.3 (With Audio)",
        provider_name=caps.provider_name,
        model_id=caps.model_id,
        is_configured=configured,
        provider_message=msg,
        supported_durations=list(caps.supported_durations),
        supported_resolutions=list(caps.supported_resolutions),
        resolution_labels=dict(LTX_RESOLUTION_LABELS),
        supported_aspect_ratios=list(caps.supported_aspect_ratios),
        aspect_ratios_by_resolution=(
            {res: list(ratios) for res, ratios in caps.aspect_ratios_by_resolution.items()}
            if caps.aspect_ratios_by_resolution
            else None
        ),
        supports_image_to_video=caps.supports_image_to_video,
        supports_negative_prompt=caps.supports_negative_prompt,
        supports_audio=caps.supports_audio,
        supports_steps=caps.supports_steps,
        supports_guidance=caps.supports_guidance,
        max_prompt_length=caps.max_prompt_length,
        estimated_gpu_seconds=caps.estimated_gpu_seconds,
        gpu_seconds_by_resolution={
            "512p": estimate_ltx_gpu_seconds(4, "512p"),
            "720p": estimate_ltx_gpu_seconds(4, "720p"),
            "1024p_upscaled": estimate_ltx_gpu_seconds(4, "1024p_upscaled"),
        },
        credit_cost_by_resolution=cost_map,
        gpu_seconds_by_duration=gpu_seconds_by_duration,
        credit_costs_by_duration=credit_costs_by_duration,
    )


def get_video_capabilities(
    db: Session,
    user_id: uuid.UUID,
    video_provider: VideoProvider,
    video_i2v_provider: VideoProvider | None = None,
    ltx_video_provider: VideoProvider | None = None,
) -> VideoCapabilitiesResponse:
    caps = video_provider.capabilities()
    has_personal = has_user_hf_token(db, user_id=user_id)
    configured = _provider_configured_for_user(
        video_provider, has_personal_token=has_personal
    )
    supported_durations = _supported_video_durations(
        video_provider, video_i2v_provider, has_personal_token=has_personal
    )
    ltx_caps = _build_ltx_engine_capabilities(
        db, ltx_video_provider, is_i2v=False, has_personal_token=has_personal
    )
    profile = db.scalar(select(Profile).where(Profile.id == user_id))
    used_bytes = int(profile.storage_used_bytes if profile else 0)
    cap_bytes = get_per_user_storage_cap_bytes(db)
    balances = get_credit_balances(db, user_id)

    return VideoCapabilitiesResponse(
        provider_name=caps.provider_name,
        model_id=caps.model_id,
        is_configured=configured,
        provider_message=(
            f"Hugging Face ZeroGPU Space ({caps.model_id}) is ready."
            if configured
            else "AI generation provider is not configured yet."
        ),
        supported_durations=supported_durations,
        supported_resolutions=list(caps.supported_resolutions),
        supported_aspect_ratios=list(caps.supported_aspect_ratios),
        supports_image_to_video=caps.supports_image_to_video,
        supports_negative_prompt=caps.supports_negative_prompt,
        max_prompt_length=caps.max_prompt_length,
        estimated_gpu_seconds=caps.estimated_gpu_seconds,
        daily_video_used=balances.app_daily_usage.video_used,
        daily_video_limit=balances.app_daily_usage.video_limit,
        hf_gpu_seconds_used=balances.app_daily_usage.hf_gpu_seconds_used,
        hf_gpu_seconds_limit=balances.app_daily_usage.hf_gpu_seconds_limit,
        default_steps=caps.default_steps,
        max_steps=caps.max_steps,
        default_guidance_scale=caps.default_guidance_scale,
        default_guidance_scale_2=caps.default_guidance_scale_2,
        storage_used_bytes=used_bytes,
        storage_cap_bytes=cap_bytes,
        ltx=ltx_caps,
        using_personal_hf_token=has_personal,
    )


def get_video_i2v_capabilities(
    db: Session,
    user_id: uuid.UUID,
    video_i2v_provider: VideoProvider,
    vision_provider: ImageProvider,
    ltx_video_provider: VideoProvider | None = None,
) -> VideoI2VCapabilitiesResponse:
    caps = video_i2v_provider.i2v_capabilities()
    has_personal = has_user_hf_token(db, user_id=user_id)
    i2v_ok = _provider_configured_for_user(
        video_i2v_provider, has_personal_token=has_personal
    )
    supported_durations = _supported_i2v_durations(
        video_i2v_provider, has_personal_token=has_personal
    )
    vision_ok = vision_provider.is_vision_safety_configured()
    configured = i2v_ok and vision_ok
    ltx_caps = _build_ltx_engine_capabilities(
        db,
        ltx_video_provider,
        is_i2v=True,
        vision_configured=vision_ok,
        has_personal_token=has_personal,
    )
    vision_model = vision_provider.edit_capabilities().vision_safety_model
    profile = db.scalar(select(Profile).where(Profile.id == user_id))
    used_bytes = int(profile.storage_used_bytes if profile else 0)
    cap_bytes = get_per_user_storage_cap_bytes(db)
    balances = get_credit_balances(db, user_id)
    i2v_quote = quote_generation(
        db,
        user_id,
        QuoteRequest(
            media_type="video",
            duration_seconds=4,
            resolution="480p",
            job_type="image_to_video",
        ),
        uses_personal_hf_token=has_personal,
    )

    if configured:
        msg = f"Hugging Face ZeroGPU Space ({caps.model_id}) and vision safety check are ready."
    elif not i2v_ok:
        msg = "Image-to-Video provider is not configured yet (HF_TOKEN / HF_I2V_SPACE)."
    else:
        msg = "Uploaded image safety check is unavailable. Configure Cloudflare vision safety first."

    return VideoI2VCapabilitiesResponse(
        provider_name=caps.provider_name,
        model_id=caps.model_id,
        vision_safety_model=vision_model,
        is_configured=configured,
        provider_message=msg,
        supported_durations=supported_durations,
        supported_resolutions=list(caps.supported_resolutions),
        supported_input_mime_types=["image/png", "image/jpeg", "image/webp"],
        max_input_bytes=MAX_UPLOAD_IMAGE_BYTES,
        supports_negative_prompt=caps.supports_negative_prompt,
        max_prompt_length=caps.max_prompt_length,
        estimated_gpu_seconds=caps.estimated_gpu_seconds,
        credit_cost=i2v_quote.credit_cost,
        daily_video_used=balances.app_daily_usage.video_used,
        daily_video_limit=balances.app_daily_usage.video_limit,
        hf_gpu_seconds_used=balances.app_daily_usage.hf_gpu_seconds_used,
        hf_gpu_seconds_limit=balances.app_daily_usage.hf_gpu_seconds_limit,
        default_steps=caps.default_steps,
        max_steps=caps.max_steps,
        default_guidance_scale=caps.default_guidance_scale,
        default_guidance_scale_2=caps.default_guidance_scale_2,
        cf_neurons_used=balances.app_daily_usage.cf_neurons_used,
        cf_neurons_limit=balances.app_daily_usage.cf_neurons_limit,
        storage_used_bytes=used_bytes,
        storage_cap_bytes=cap_bytes,
        ltx=ltx_caps,
        using_personal_hf_token=has_personal,
    )


def get_image_edit_capabilities(
    db: Session,
    user_id: uuid.UUID,
    image_provider: ImageProvider,
) -> ImageEditCapabilitiesResponse:
    caps = image_provider.edit_capabilities()
    configured = image_provider.is_configured() and image_provider.is_vision_safety_configured()
    profile = db.scalar(select(Profile).where(Profile.id == user_id))
    used_bytes = int(profile.storage_used_bytes if profile else 0)
    cap_bytes = get_per_user_storage_cap_bytes(db)
    cf_used, _ = get_cf_neuron_usage(db)
    cf_limit = get_cf_neuron_limit(db)
    edit_quote = quote_generation(
        db,
        user_id,
        QuoteRequest(media_type="image", quality="standard_editing"),
    )

    return ImageEditCapabilitiesResponse(
        provider_name=caps.provider_name,
        model_id=caps.model_id,
        vision_safety_model=caps.vision_safety_model,
        is_configured=configured,
        provider_message=(
            "Cloudflare Workers AI FLUX.2 klein editor and vision safety model are ready."
            if configured
            else "AI image editing or vision safety service is not configured yet."
        ),
        supported_aspect_ratios=list(caps.supported_aspect_ratios),
        supported_input_mime_types=list(caps.supported_input_mime_types),
        max_input_bytes=caps.max_input_bytes,
        max_input_dimension=caps.max_input_dimension,
        max_prompt_length=caps.max_prompt_length,
        credit_cost=edit_quote.credit_cost,
        cf_neurons_used=cf_used,
        cf_neurons_limit=cf_limit,
        storage_used_bytes=used_bytes,
        storage_cap_bytes=cap_bytes,
    )


def _resolve_target_project(
    db: Session,
    user_id: uuid.UUID,
    project_id: uuid.UUID | None,
) -> Project:
    if project_id is not None:
        project = db.scalar(
            select(Project).where(Project.id == project_id, Project.user_id == user_id)
        )
        if project is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Selected project was not found.",
            )
        return project

    default_project = db.scalar(
        select(Project).where(
            Project.user_id == user_id,
            Project.is_default.is_(True),
        )
    )
    if default_project is not None:
        return default_project

    now = datetime.now(timezone.utc)
    default_project = Project(
        user_id=user_id,
        title="My First Project",
        description="Default project created automatically for saved generations.",
        is_default=True,
        created_at=now,
        updated_at=now,
    )
    db.add(default_project)
    db.commit()
    db.refresh(default_project)
    return default_project


def _to_media_out(
    asset: MediaAsset,
    signed_urls: dict[str, str],
) -> MediaAssetOut:
    preview_url = signed_urls.get(asset.storage_path)
    preview_error = None if preview_url else "Preview unavailable"
    return MediaAssetOut(
        id=asset.id,
        job_id=asset.job_id,
        project_id=asset.project_id,
        media_type=asset.media_type,
        storage_bucket=asset.storage_bucket,
        storage_path=asset.storage_path,
        mime_type=asset.mime_type,
        file_size_bytes=asset.file_size_bytes,
        width=asset.width,
        height=asset.height,
        duration_seconds=asset.duration_seconds,
        aspect_ratio=asset.aspect_ratio,
        prompt_snapshot=asset.prompt_snapshot,
        settings_snapshot=asset.settings_snapshot or {},
        is_reported=asset.is_reported,
        report_reason=asset.report_reason,
        created_at=asset.created_at,
        preview_url=preview_url,
        preview_error=preview_error,
    )


def _batch_sign_assets(
    assets: list[MediaAsset],
    storage_service: StorageService,
) -> dict[str, str]:
    if not assets or not storage_service.is_configured():
        return {}
    paths = list({asset.storage_path for asset in assets if asset.storage_path})
    if not paths:
        return {}
    try:
        return storage_service.create_signed_urls_batch(paths, expires_in=3600)
    except StorageError as exc:
        logger.warning("Could not batch sign media previews: %s", exc)
        signed: dict[str, str] = {}
        for path in paths:
            try:
                url, _ = storage_service.create_signed_url(path, expires_in=3600)
                signed[path] = url
            except StorageError:
                continue
        return signed


def _serialize_jobs(
    db: Session,
    jobs: list[GenerationJob],
    storage_service: StorageService,
) -> list[GenerationJobOut]:
    if not jobs:
        return []
    job_ids = [j.id for j in jobs]
    assets = list(
        db.scalars(
            select(MediaAsset)
            .where(MediaAsset.job_id.in_(job_ids))
            .order_by(MediaAsset.created_at.desc())
        )
    )
    asset_by_job_id: dict[uuid.UUID, MediaAsset] = {}
    for asset in assets:
        if asset.job_id is not None and asset.job_id not in asset_by_job_id:
            asset_by_job_id[asset.job_id] = asset

    signed_urls = _batch_sign_assets(list(asset_by_job_id.values()), storage_service)

    result: list[GenerationJobOut] = []
    for job in jobs:
        linked_asset = asset_by_job_id.get(job.id)
        result.append(
            GenerationJobOut(
                id=job.id,
                project_id=job.project_id,
                job_type=job.job_type,
                status=job.status,
                status_label=STATUS_LABELS.get(job.status, job.status.replace("_", " ").title()),
                original_prompt=job.original_prompt,
                normalized_prompt=job.normalized_prompt,
                negative_prompt=job.negative_prompt,
                detected_language=job.detected_language,
                provider_name=job.provider_name,
                model_name=job.model_name,
                settings_json=job.settings_json or {},
                credit_cost=job.credit_cost,
                refunded=job.refunded,
                error_message=job.error_message,
                duration_ms=job.duration_ms,
                started_at=job.started_at,
                completed_at=job.completed_at,
                created_at=job.created_at,
                updated_at=job.updated_at,
                media=_to_media_out(linked_asset, signed_urls) if linked_asset else None,
            )
        )
    return result


def _replay_existing_job(
    db: Session,
    *,
    user_id: uuid.UUID,
    scoped_key: str,
    wallet_type: str,
    storage_service: StorageService,
) -> GenerationCreateResponse | None:
    existing_job = db.scalar(
        select(GenerationJob).where(GenerationJob.idempotency_key == scoped_key)
    )
    if existing_job is None:
        return None
    wallet = db.scalar(
        select(CreditWallet).where(
            CreditWallet.user_id == user_id,
            CreditWallet.wallet_type == wallet_type,
        )
    )
    serialized = _serialize_jobs(db, [existing_job], storage_service)[0]
    return GenerationCreateResponse(
        job=serialized,
        remaining_balance=int(wallet.balance if wallet else 0),
        replayed=True,
    )


def _preflight_and_moderate(
    db: Session,
    *,
    user_id: uuid.UUID,
    quote_req: QuoteRequest,
    raw_prompt: str,
    negative_prompt: str | None,
    project_id: uuid.UUID | None,
    prompt_assistant: ImageProvider | None,
    uses_personal_hf_token: bool = False,
) -> tuple[Project, NormalizedPromptResult]:
    original_prompt = clean_prompt_text(raw_prompt)

    quote = quote_generation(
        db,
        user_id,
        quote_req,
        uses_personal_hf_token=uses_personal_hf_token,
    )
    if not quote.quota_available:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=QUOTA_EXCEEDED_MESSAGE,
        )
    if not quote.can_afford:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=quote.reason or "Insufficient credits",
        )

    profile = db.scalar(select(Profile).where(Profile.id == user_id))
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User profile not found. Call POST /api/v1/auth/sync first.",
        )
    storage_cap_bytes = get_per_user_storage_cap_bytes(db)
    if profile.storage_used_bytes >= storage_cap_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Free storage cap (50 MB) reached. Delete old media in My Creations before generating more.",
        )

    target_project = _resolve_target_project(db, user_id, project_id)

    text_client = prompt_assistant if (prompt_assistant and hasattr(prompt_assistant, "run_text_chat")) else None
    mod_client = prompt_assistant if (prompt_assistant and hasattr(prompt_assistant, "run_moderation_check")) else None
    if prompt_assistant is not None and prompt_assistant.is_configured():
        check_cf_neuron_quota(db, additional_neurons=CF_NEURON_COSTS["text_safety"])

    def _track_text_safety() -> None:
        record_cf_neuron_usage(
            db, category="text_safety", neurons=CF_NEURON_COSTS["text_safety"]
        )

    try:
        normalized_res = normalize_prompt(
            original_prompt,
            ai_client=text_client,  # type: ignore[arg-type]
            media_type="video" if quote_req.media_type == "video" else "image",
        )
        if normalized_res.used_ai_normalization:
            record_cf_neuron_usage(
                db, category="translation", neurons=CF_NEURON_COSTS["translation"]
            )
        enforce_prompt_safety(
            original_prompt=normalized_res.original_prompt,
            normalized_prompt=normalized_res.normalized_prompt,
            ai_client=mod_client,  # type: ignore[arg-type]
            on_ai_call=_track_text_safety,
        )
        if negative_prompt and negative_prompt.strip():
            enforce_prompt_safety(
                original_prompt=negative_prompt.strip(),
                ai_client=mod_client,  # type: ignore[arg-type]
                on_ai_call=_track_text_safety,
            )
    except ProviderQuotaError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
        ) from exc
    except ProviderNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except ProviderError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    return target_project, normalized_res


def submit_image_generation(
    db: Session,
    *,
    user_id: uuid.UUID,
    payload: ImageGenerationRequest,
    idempotency_key: str,
    image_provider: ImageProvider,
    storage_service: StorageService,
) -> tuple[GenerationCreateResponse, bool]:
    """
    Validate request, check prompt safety & language normalization, reserve credits atomically,
    and prepare a persistent Text-to-Image generation job for background execution.
    """
    if not image_provider.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI generation provider is not configured yet.",
        )
    if not storage_service.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Private cloud storage is not configured yet.",
        )

    cleaned_key = idempotency_key.strip()
    if not cleaned_key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Idempotency-Key header is required.",
        )

    caps = image_provider.capabilities()
    if payload.aspect_ratio not in caps.supported_aspect_ratios:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Connected provider supports aspect ratios "
                f"{', '.join(caps.supported_aspect_ratios)} only."
            ),
        )
    if payload.quality not in caps.supported_qualities:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Connected model ({caps.model_id}) supports quality options "
                f"{', '.join(caps.supported_qualities)} only."
            ),
        )
    if payload.aspect_ratio != "1:1" and payload.quality != "standard":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "Non-1:1 aspect ratios use FLUX.2 klein at fixed 4 steps (standard quality, 5 credits). "
                "High-Quality 8 steps is supported on 1:1 FLUX.1 schnell only."
            ),
        )

    replay = _replay_existing_job(
        db,
        user_id=user_id,
        scoped_key=f"{user_id}:{cleaned_key}",
        wallet_type="image",
        storage_service=storage_service,
    )
    if replay is not None:
        return replay, False

    quote_req = QuoteRequest(
        media_type="image",
        quality=payload.quality,
        aspect_ratio=payload.aspect_ratio,
    )
    target_project, normalized_res = _preflight_and_moderate(
        db,
        user_id=user_id,
        quote_req=quote_req,
        raw_prompt=payload.prompt,
        negative_prompt=None,
        project_id=payload.project_id,
        prompt_assistant=image_provider,
    )

    job, remaining_balance, replayed = reserve_generation_credits(
        db,
        user_id=user_id,
        quote_req=quote_req,
        original_prompt=normalized_res.original_prompt,
        idempotency_key=cleaned_key,
        project_id=target_project.id,
        job_type_override="text_to_image",
    )

    if not replayed:
        try:
            uses_klein = payload.aspect_ratio != "1:1"
            steps = 4 if uses_klein else (8 if payload.quality == "high_quality" else 4)
            selected_model = (
                image_provider.edit_capabilities().model_id if uses_klein else caps.model_id
            )
            job.normalized_prompt = normalized_res.normalized_prompt
            job.detected_language = normalized_res.detected_language
            job.provider_name = caps.provider_name
            job.model_name = selected_model
            job.status = "waiting_in_queue"
            job.settings_json = {
                **(job.settings_json or {}),
                "quality": payload.quality,
                "aspect_ratio": payload.aspect_ratio,
                "steps": steps,
                **({"seed": payload.seed} if payload.seed is not None else {}),
            }
            job.updated_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(job)
        except Exception as exc:
            db.rollback()
            refund_failed_job(
                db,
                job_id=job.id,
                user_id=user_id,
                error_message="Failed to enqueue image generation job. Credits refunded.",
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Could not enqueue generation job. Reserved credits were refunded.",
            ) from exc

    serialized = _serialize_jobs(db, [job], storage_service)[0]
    return (
        GenerationCreateResponse(
            job=serialized,
            remaining_balance=remaining_balance,
            replayed=replayed,
        ),
        not replayed,
    )


def submit_video_generation(
    db: Session,
    *,
    user_id: uuid.UUID,
    payload: VideoGenerationRequest,
    idempotency_key: str,
    video_provider: VideoProvider,
    storage_service: StorageService,
    prompt_assistant: ImageProvider | None = None,
    video_i2v_provider: VideoProvider | None = None,
    ltx_video_provider: VideoProvider | None = None,
    settings: Settings | None = None,
) -> tuple[GenerationCreateResponse, bool]:
    """
    Validate requested video settings against live Space capabilities, run safety moderation &
    multilingual normalization, atomically reserve credits + app daily limit, and queue the job.
    """
    engine = payload.engine
    active_provider = ltx_video_provider if engine == "ltx" else video_provider
    personal_hf_token = _resolve_personal_hf_token_for_submit(
        db, user_id=user_id, settings=settings
    )
    uses_personal_hf = personal_hf_token is not None

    if not _provider_configured_for_user(
        active_provider, has_personal_token=uses_personal_hf
    ):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI generation provider is not configured yet.",
        )
    if not storage_service.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Private cloud storage is not configured yet.",
        )

    cleaned_key = idempotency_key.strip()
    if not cleaned_key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Idempotency-Key header is required.",
        )

    caps = active_provider.capabilities()
    supported_durations = (
        list(caps.supported_durations)
        if engine == "ltx"
        else _supported_video_durations(
            active_provider, video_i2v_provider, has_personal_token=uses_personal_hf
        )
    )
    if payload.duration_seconds not in supported_durations:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Connected model ({caps.model_id}) supports durations "
                f"{', '.join(str(d) + 's' for d in supported_durations)} only."
            ),
        )
    resolved_resolution = (
        "512p" if (engine == "ltx" and payload.resolution == "480p") else payload.resolution
    )
    if resolved_resolution not in caps.supported_resolutions:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Connected model ({caps.model_id}) supports resolutions "
                f"{', '.join(caps.supported_resolutions)} only."
            ),
        )
    if payload.aspect_ratio not in caps.supported_aspect_ratios:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Connected model ({caps.model_id}) supports aspect ratios "
                f"{', '.join(caps.supported_aspect_ratios)} only."
            ),
        )
    if (
        caps.aspect_ratios_by_resolution
        and resolved_resolution in caps.aspect_ratios_by_resolution
        and payload.aspect_ratio not in caps.aspect_ratios_by_resolution[resolved_resolution]
    ):
        allowed = ", ".join(caps.aspect_ratios_by_resolution[resolved_resolution])
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"1024p (Upscaled) on {caps.model_id} is only available for aspect ratios "
                f"{allowed}. No credits were charged."
            ),
        )

    replay = _replay_existing_job(
        db,
        user_id=user_id,
        scoped_key=f"{user_id}:{cleaned_key}",
        wallet_type="video",
        storage_service=storage_service,
    )
    if replay is not None:
        return replay, False

    quote_req = QuoteRequest(
        media_type="video",
        duration_seconds=payload.duration_seconds,  # type: ignore[arg-type]
        resolution=resolved_resolution,  # type: ignore[arg-type]
        engine=engine,
        aspect_ratio=payload.aspect_ratio,
        steps=payload.steps,
    )
    clean_neg = (
        None
        if engine == "ltx" or not caps.supports_negative_prompt
        else (payload.negative_prompt.strip() if payload.negative_prompt else None)
    )
    clean_enhanced = (
        clean_prompt_text(payload.enhanced_prompt)
        if payload.enhanced_prompt and payload.enhanced_prompt.strip()
        else None
    )
    target_project, normalized_res = _preflight_and_moderate(
        db,
        user_id=user_id,
        quote_req=quote_req,
        raw_prompt=payload.prompt,
        negative_prompt=clean_neg,
        project_id=payload.project_id,
        prompt_assistant=prompt_assistant,
        uses_personal_hf_token=uses_personal_hf,
    )
    if clean_enhanced and clean_enhanced.lower() != normalized_res.normalized_prompt.lower():
        mod_client = (
            prompt_assistant
            if (prompt_assistant and hasattr(prompt_assistant, "run_moderation_check"))
            else None
        )
        if prompt_assistant is not None and prompt_assistant.is_configured():
            check_cf_neuron_quota(db, additional_neurons=CF_NEURON_COSTS["text_safety"])
        try:
            enforce_prompt_safety(
                original_prompt=clean_enhanced,
                ai_client=mod_client,  # type: ignore[arg-type]
                on_ai_call=lambda: record_cf_neuron_usage(
                    db, category="text_safety", neurons=CF_NEURON_COSTS["text_safety"]
                ),
            )
        except ProviderQuotaError as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
            ) from exc
        except ProviderError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
            ) from exc

    job, remaining_balance, replayed = reserve_generation_credits(
        db,
        user_id=user_id,
        quote_req=quote_req,
        original_prompt=normalized_res.original_prompt,
        idempotency_key=cleaned_key,
        project_id=target_project.id,
        job_type_override="text_to_video",
        uses_personal_hf_token=uses_personal_hf,
    )

    if not replayed:
        try:
            resolved_g1 = round(float(payload.guidance_scale), 2)
            resolved_g2 = round(
                float(
                    payload.guidance_scale_2
                    if payload.guidance_scale_2 is not None
                    else caps.default_guidance_scale_2
                ),
                2,
            )
            _, est_gpu = _hf_gpu_seconds_for_quote(
                quote_req, job_type_override="text_to_video"
            )
            ltx_dims = (
                LTX_RESOLUTION_DIMENSIONS.get(resolved_resolution, {}).get(payload.aspect_ratio)
                if engine == "ltx"
                else None
            )
            final_sent_prompt = clean_enhanced or normalized_res.normalized_prompt
            job.normalized_prompt = final_sent_prompt
            job.negative_prompt = clean_neg
            job.detected_language = normalized_res.detected_language
            job.provider_name = caps.provider_name
            job.model_name = caps.model_id
            job.status = "waiting_in_queue"
            job.settings_json = {
                **(job.settings_json or {}),
                "engine": engine,
                "supports_audio": caps.supports_audio,
                "duration_seconds": payload.duration_seconds,
                "resolution": resolved_resolution,
                "aspect_ratio": payload.aspect_ratio,
                **({"width": ltx_dims[0], "height": ltx_dims[1]} if ltx_dims else {}),
                "steps": payload.steps,
                "guidance_scale": resolved_g1,
                "guidance_scale_2": resolved_g2,
                "estimated_gpu_seconds": est_gpu,
                "used_prompt_enhancer": bool(
                    clean_enhanced
                    and clean_enhanced.lower() != normalized_res.normalized_prompt.lower()
                ),
                "literal_normalized_prompt": normalized_res.normalized_prompt,
                "space_id": caps.model_id,
                "clip_chaining": (engine == "wan" and payload.duration_seconds in (6, 8)),
                "subclip_durations": (
                    [3, 3]
                    if (engine == "wan" and payload.duration_seconds == 6)
                    else (
                        [4, 4]
                        if (engine == "wan" and payload.duration_seconds == 8)
                        else [payload.duration_seconds]
                    )
                ),
            }
            job.updated_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(job)
        except Exception as exc:
            db.rollback()
            refund_failed_job(
                db,
                job_id=job.id,
                user_id=user_id,
                error_message="Failed to enqueue video generation job. Credits refunded.",
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Could not enqueue video job. Reserved credits were refunded.",
            ) from exc

    serialized = _serialize_jobs(db, [job], storage_service)[0]
    return (
        GenerationCreateResponse(
            job=serialized,
            remaining_balance=remaining_balance,
            replayed=replayed,
        ),
        not replayed,
    )


def _persist_generated_asset(
    db: Session,
    *,
    job: GenerationJob,
    media_type: str,
    raw_bytes: bytes,
    mime_type: str,
    object_path: str,
    width: int | None,
    height: int | None,
    duration_seconds: float | None,
    aspect_ratio: str,
    provider_name: str,
    model_name: str,
    start_monotonic: float,
    storage_service: StorageService,
) -> str:
    profile = db.scalar(
        select(Profile)
        .where(Profile.id == job.user_id)
        .with_for_update()
    )
    if profile is None:
        raise StorageError("User profile disappeared while saving generated media.")

    storage_cap_bytes = get_per_user_storage_cap_bytes(db)
    file_size = len(raw_bytes)
    if profile.storage_used_bytes + file_size > storage_cap_bytes:
        raise StorageCapExceededError(
            "Free storage cap (50 MB) reached. Delete old media in My Creations before generating more."
        )

    uploaded_path = storage_service.upload_bytes(object_path, raw_bytes, mime_type)

    completed_now = datetime.now(timezone.utc)
    elapsed_ms = max(1, int((time.monotonic() - start_monotonic) * 1000))
    settings_dict = job.settings_json or {}

    asset = MediaAsset(
        user_id=job.user_id,
        job_id=job.id,
        project_id=job.project_id,
        media_type=media_type,
        storage_bucket=storage_service.bucket_name,
        storage_path=uploaded_path,
        mime_type=mime_type,
        file_size_bytes=file_size,
        width=width,
        height=height,
        duration_seconds=duration_seconds,
        aspect_ratio=aspect_ratio,
        prompt_snapshot=job.original_prompt,
        settings_snapshot={
            **settings_dict,
            "normalized_prompt": job.normalized_prompt,
            "detected_language": job.detected_language,
            "provider_name": provider_name,
            "model_name": model_name,
        },
        is_reported=False,
        created_at=completed_now,
        updated_at=completed_now,
    )
    db.add(asset)

    profile.storage_used_bytes = int(profile.storage_used_bytes) + file_size
    profile.updated_at = completed_now

    job.status = "completed"
    job.completed_at = completed_now
    job.duration_ms = elapsed_ms
    job.updated_at = completed_now
    db.commit()
    return uploaded_path


def _handle_worker_exception(
    db: Session,
    *,
    job_id: uuid.UUID,
    exc: Exception,
    uploaded_path: str | None,
    start_monotonic: float,
    storage_service: StorageService,
    uses_personal_hf_token: bool = False,
    scrub_token: str | None = None,
) -> None:
    db.rollback()
    if uploaded_path is not None:
        try:
            storage_service.delete_object(uploaded_path)
        except StorageError as cleanup_exc:
            logger.warning("Orphan object cleanup failed for %s: %s", uploaded_path, cleanup_exc)

    if isinstance(exc, ProviderQuotaError):
        if uses_personal_hf_token:
            raw_msg = redact_hf_tokens(str(exc), extra_token=scrub_token).strip()
            error_msg = (
                raw_msg
                if "personal" in raw_msg.lower()
                else (
                    "Your personal Hugging Face ZeroGPU quota is exhausted for today. "
                    "Try again later or remove your token in Settings. Reserved credits were refunded."
                )
            )
        else:
            error_msg = QUOTA_EXCEEDED_MESSAGE
    elif isinstance(exc, (ProviderNotConfiguredError, ProviderError, StorageError)):
        error_msg = redact_hf_tokens(str(exc), extra_token=scrub_token)
    else:
        logger.exception("Unexpected error processing generation job %s", job_id)
        error_msg = "Unexpected server error during generation. Reserved credits refunded."

    elapsed_ms = max(0, int((time.monotonic() - start_monotonic) * 1000))
    failed_job, _, _ = refund_failed_job(
        db,
        job_id=job_id,
        error_message=error_msg,
    )
    if failed_job.duration_ms is None:
        failed_job.duration_ms = elapsed_ms
        db.commit()


def process_image_generation_job(
    job_id: uuid.UUID,
    *,
    session_factory: sessionmaker[Session],
    image_provider: ImageProvider,
    storage_service: StorageService,
) -> None:
    """Execute a queued Text-to-Image job with exact refund on any error."""
    start_monotonic = time.monotonic()
    uploaded_path: str | None = None

    with session_factory() as db:
        try:
            job = db.scalar(select(GenerationJob).where(GenerationJob.id == job_id))
            if job is None or job.status not in IN_FLIGHT_STATUSES:
                return

            now = datetime.now(timezone.utc)
            job.status = "generating"
            job.started_at = job.started_at or now
            job.updated_at = now
            db.commit()

            settings_dict = job.settings_json or {}
            quality = str(settings_dict.get("quality") or "standard")
            aspect_ratio = str(settings_dict.get("aspect_ratio") or "1:1")
            seed_val = settings_dict.get("seed")
            seed = int(seed_val) if isinstance(seed_val, int) else None

            output = image_provider.generate_image(
                ImageGenerationInput(
                    original_prompt=job.original_prompt,
                    normalized_prompt=job.normalized_prompt or job.original_prompt,
                    quality=quality,
                    aspect_ratio=aspect_ratio,
                    seed=seed,
                )
            )

            job.status = "saving"
            job.updated_at = datetime.now(timezone.utc)
            db.commit()

            uploaded_path = _persist_generated_asset(
                db,
                job=job,
                media_type="image",
                raw_bytes=output.image_bytes,
                mime_type=output.mime_type,
                object_path=f"users/{job.user_id}/images/{job.id}.{output.file_extension}",
                width=output.width,
                height=output.height,
                duration_seconds=None,
                aspect_ratio=output.aspect_ratio,
                provider_name=output.provider_name,
                model_name=output.model_name,
                start_monotonic=start_monotonic,
                storage_service=storage_service,
            )
        except Exception as exc:
            _handle_worker_exception(
                db,
                job_id=job_id,
                exc=exc,
                uploaded_path=uploaded_path,
                start_monotonic=start_monotonic,
                storage_service=storage_service,
            )


def _moderate_uploaded_image_and_prompts(
    db: Session,
    *,
    original_prompt: str,
    negative_prompt: str | None,
    prepared_bytes: bytes,
    prepared_mime: str,
    vision_client: ImageProvider,
    media_type: str = "image",
    enhanced_prompt: str | None = None,
) -> tuple[NormalizedPromptResult, VisionSafetyResult]:
    needed_neurons = (
        CF_NEURON_COSTS["image_safety"]
        + CF_NEURON_COSTS["text_safety"]
        + (CF_NEURON_COSTS["text_safety"] if negative_prompt and negative_prompt.strip() else 0)
        + (CF_NEURON_COSTS["text_safety"] if enhanced_prompt and enhanced_prompt.strip() else 0)
    )
    check_cf_neuron_quota(db, additional_neurons=needed_neurons)

    try:
        text_client = vision_client if hasattr(vision_client, "run_text_chat") else None
        normalized_res = normalize_prompt(
            original_prompt,
            ai_client=text_client,  # type: ignore[arg-type]
            media_type=media_type,
        )
        if normalized_res.used_ai_normalization:
            record_cf_neuron_usage(
                db, category="translation", neurons=CF_NEURON_COSTS["translation"]
            )

        vision_verdict = enforce_uploaded_image_and_edit_safety(
            image_bytes=prepared_bytes,
            mime_type=prepared_mime,
            original_prompt=normalized_res.original_prompt,
            normalized_prompt=normalized_res.normalized_prompt,
            vision_client=vision_client,  # type: ignore[arg-type]
            on_vision_call=lambda: record_cf_neuron_usage(
                db, category="image_safety", neurons=CF_NEURON_COSTS["image_safety"]
            ),
            on_text_safety_call=lambda: record_cf_neuron_usage(
                db, category="text_safety", neurons=CF_NEURON_COSTS["text_safety"]
            ),
            on_text_chat_call=lambda: record_cf_neuron_usage(
                db, category="translation", neurons=CF_NEURON_COSTS["translation"]
            ),
        )
        if negative_prompt and negative_prompt.strip():
            mod_client = (
                vision_client if hasattr(vision_client, "run_moderation_check") else None
            )
            enforce_prompt_safety(
                original_prompt=negative_prompt.strip(),
                ai_client=mod_client,  # type: ignore[arg-type]
                on_ai_call=lambda: record_cf_neuron_usage(
                    db, category="text_safety", neurons=CF_NEURON_COSTS["text_safety"]
                ),
            )
        if enhanced_prompt and enhanced_prompt.strip():
            mod_client = (
                vision_client if hasattr(vision_client, "run_moderation_check") else None
            )
            enforce_prompt_safety(
                original_prompt=enhanced_prompt.strip(),
                ai_client=mod_client,  # type: ignore[arg-type]
                on_ai_call=lambda: record_cf_neuron_usage(
                    db, category="text_safety", neurons=CF_NEURON_COSTS["text_safety"]
                ),
            )
    except ProviderQuotaError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
        ) from exc
    except ProviderNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except ProviderError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    return normalized_res, vision_verdict


def _predict_i2v_aspect_ratio(width: int, height: int) -> str:
    if max(width, height) <= 0:
        return "1:1"
    if abs(width - height) / max(width, height) <= 0.15:
        return "1:1"
    return "16:9" if width > height else "9:16"


def submit_image_edit_generation(
    db: Session,
    *,
    user_id: uuid.UUID,
    raw_prompt: str,
    raw_image_bytes: bytes,
    aspect_ratio: str,
    confirm_image_rights: bool,
    project_id: uuid.UUID | None,
    seed: int | None,
    idempotency_key: str,
    image_provider: ImageProvider,
    storage_service: StorageService,
) -> tuple[GenerationCreateResponse, bool, bytes, str]:
    """
    Validate upload & user rights confirmation, enforce fail-closed vision + prompt safety,
    count Cloudflare neurons (even when blocked), atomically reserve 5 image credits, and
    return prepared input bytes for background FLUX.2 klein execution.
    """
    if not image_provider.is_configured() or not image_provider.is_vision_safety_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Uploaded image safety check or AI editing provider is unavailable. No credits were charged.",
        )
    if not storage_service.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Private cloud storage is not configured yet.",
        )

    cleaned_key = idempotency_key.strip()
    if not cleaned_key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Idempotency-Key header is required.",
        )

    if not confirm_image_rights:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "You must confirm you have permission to edit this image and will not "
                "create misleading content of real people."
            ),
        )

    caps = image_provider.edit_capabilities()
    if aspect_ratio not in caps.supported_aspect_ratios:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Connected model ({caps.model_id}) supports aspect ratios "
                f"{', '.join(caps.supported_aspect_ratios)} only."
            ),
        )

    replay = _replay_existing_job(
        db,
        user_id=user_id,
        scoped_key=f"{user_id}:{cleaned_key}",
        wallet_type="image",
        storage_service=storage_service,
    )
    if replay is not None:
        return replay, False, b"", "image/png"

    original_prompt = clean_prompt_text(raw_prompt)
    if len(original_prompt) < 3 or len(original_prompt) > caps.max_prompt_length:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Prompt must be between 3 and {caps.max_prompt_length} characters.",
        )

    quote_req = QuoteRequest(
        media_type="image",
        quality="standard_editing",
        aspect_ratio=aspect_ratio,
    )
    quote = quote_generation(db, user_id, quote_req)
    if not quote.quota_available:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=QUOTA_EXCEEDED_MESSAGE,
        )
    if not quote.can_afford:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=quote.reason or "Insufficient credits",
        )

    profile = db.scalar(select(Profile).where(Profile.id == user_id))
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User profile not found. Call POST /api/v1/auth/sync first.",
        )
    storage_cap_bytes = get_per_user_storage_cap_bytes(db)
    if profile.storage_used_bytes >= storage_cap_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Free storage cap reached. Delete old media in My Creations before generating more.",
        )

    try:
        prepared_bytes, prepared_mime, norm_w, norm_h = prepare_uploaded_image_for_edit(
            raw_image_bytes,
            max_bytes=caps.max_input_bytes,
            max_edge=caps.max_input_dimension,
        )
    except ProviderError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    target_project = _resolve_target_project(db, user_id, project_id)

    normalized_res, vision_verdict = _moderate_uploaded_image_and_prompts(
        db,
        original_prompt=original_prompt,
        negative_prompt=None,
        prepared_bytes=prepared_bytes,
        prepared_mime=prepared_mime,
        vision_client=image_provider,
    )

    job, remaining_balance, replayed = reserve_generation_credits(
        db,
        user_id=user_id,
        quote_req=quote_req,
        original_prompt=normalized_res.original_prompt,
        idempotency_key=cleaned_key,
        project_id=target_project.id,
        job_type_override="image_to_image",
    )

    if not replayed:
        try:
            out_w, out_h = FLUX2_KLEIN_DIMENSIONS.get(aspect_ratio, (1024, 1024))
            job.normalized_prompt = normalized_res.normalized_prompt
            job.detected_language = normalized_res.detected_language
            job.provider_name = caps.provider_name
            job.model_name = caps.model_id
            job.status = "waiting_in_queue"
            job.settings_json = {
                **(job.settings_json or {}),
                "quality": "standard_editing",
                "aspect_ratio": aspect_ratio,
                "width": out_w,
                "height": out_h,
                "steps": 4,
                "source_width": norm_w,
                "source_height": norm_h,
                "source_mime_type": prepared_mime,
                "confirm_image_rights": True,
                "contains_real_person": vision_verdict.contains_real_person,
                "image_safety_summary": vision_verdict.summary,
                **({"seed": seed} if seed is not None else {}),
            }
            job.updated_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(job)
        except Exception as exc:
            db.rollback()
            refund_failed_job(
                db,
                job_id=job.id,
                user_id=user_id,
                error_message="Failed to enqueue image editing job. Credits refunded.",
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Could not enqueue image editing job. Reserved credits were refunded.",
            ) from exc

    serialized = _serialize_jobs(db, [job], storage_service)[0]
    return (
        GenerationCreateResponse(
            job=serialized,
            remaining_balance=remaining_balance,
            replayed=replayed,
        ),
        not replayed,
        prepared_bytes,
        prepared_mime,
    )


def submit_video_i2v_generation(
    db: Session,
    *,
    user_id: uuid.UUID,
    raw_prompt: str,
    enhanced_prompt: str | None = None,
    negative_prompt: str | None,
    raw_image_bytes: bytes,
    duration_seconds: int,
    resolution: str,
    engine: str = "wan",
    aspect_ratio: str = "auto",
    steps: int = 4,
    guidance_scale: float = 1.0,
    guidance_scale_2: float | None = None,
    confirm_image_rights: bool,
    project_id: uuid.UUID | None,
    idempotency_key: str,
    video_i2v_provider: VideoProvider,
    vision_client: ImageProvider,
    storage_service: StorageService,
    ltx_video_provider: VideoProvider | None = None,
    settings: Settings | None = None,
) -> tuple[GenerationCreateResponse, bool, bytes]:
    """
    Validate uploaded image, user rights checkbox, Space capabilities, and fail-closed
    vision + prompt safety BEFORE reserving credits, then queue sequential I2V worker.
    """
    active_provider = ltx_video_provider if engine == "ltx" else video_i2v_provider
    personal_hf_token = _resolve_personal_hf_token_for_submit(
        db, user_id=user_id, settings=settings
    )
    uses_personal_hf = personal_hf_token is not None

    if (
        not _provider_configured_for_user(
            active_provider, has_personal_token=uses_personal_hf
        )
        or not vision_client.is_vision_safety_configured()
    ):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Uploaded image safety check or Image-to-Video provider is unavailable. No credits were charged.",
        )
    if not storage_service.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Private cloud storage is not configured yet.",
        )

    cleaned_key = idempotency_key.strip()
    if not cleaned_key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Idempotency-Key header is required.",
        )

    if not confirm_image_rights:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "You must confirm you have permission to use this image and will not "
                "create misleading content of real people."
            ),
        )

    caps = active_provider.i2v_capabilities()
    supported_durations = (
        list(caps.supported_durations)
        if engine == "ltx"
        else _supported_i2v_durations(
            active_provider, has_personal_token=uses_personal_hf
        )
    )
    if duration_seconds not in supported_durations:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Connected model ({caps.model_id}) supports durations "
                f"{', '.join(str(d) + 's' for d in supported_durations)} only."
            ),
        )
    resolved_resolution = (
        "512p" if (engine == "ltx" and resolution == "480p") else resolution
    )
    if resolved_resolution not in caps.supported_resolutions:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Connected model ({caps.model_id}) supports resolutions "
                f"{', '.join(caps.supported_resolutions)} only."
            ),
        )

    cleaned_ratio = (aspect_ratio or "auto").strip() or "auto"
    if engine == "ltx" and cleaned_ratio != "auto":
        if cleaned_ratio not in caps.supported_aspect_ratios:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"Connected model ({caps.model_id}) supports aspect ratios "
                    f"{', '.join(caps.supported_aspect_ratios)} only."
                ),
            )
        if (
            caps.aspect_ratios_by_resolution
            and resolved_resolution in caps.aspect_ratios_by_resolution
            and cleaned_ratio not in caps.aspect_ratios_by_resolution[resolved_resolution]
        ):
            allowed = ", ".join(caps.aspect_ratios_by_resolution[resolved_resolution])
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"1024p (Upscaled) on {caps.model_id} is only available for aspect ratios "
                    f"{allowed}. No credits were charged."
                ),
            )

    replay = _replay_existing_job(
        db,
        user_id=user_id,
        scoped_key=f"{user_id}:{cleaned_key}",
        wallet_type="video",
        storage_service=storage_service,
    )
    if replay is not None:
        return replay, False, b""

    original_prompt = clean_prompt_text(raw_prompt)
    if len(original_prompt) < 3 or len(original_prompt) > caps.max_prompt_length:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Prompt must be between 3 and {caps.max_prompt_length} characters.",
        )
    clean_neg = (
        None
        if engine == "ltx" or not caps.supports_negative_prompt
        else (negative_prompt.strip()[:1000] if negative_prompt and negative_prompt.strip() else None)
    )
    clean_enhanced = (
        clean_prompt_text(enhanced_prompt)
        if enhanced_prompt and enhanced_prompt.strip()
        else None
    )

    try:
        prepared_bytes, prepared_mime, norm_w, norm_h = prepare_uploaded_image_for_video(
            raw_image_bytes,
            max_bytes=MAX_UPLOAD_IMAGE_BYTES,
            max_edge=1280,
        )
    except ProviderError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    resolved_aspect = (
        (
            predict_ltx_aspect_ratio_from_dims(norm_w, norm_h)
            if cleaned_ratio == "auto"
            else cleaned_ratio
        )
        if engine == "ltx"
        else _predict_i2v_aspect_ratio(norm_w, norm_h)
    )
    if (
        engine == "ltx"
        and caps.aspect_ratios_by_resolution
        and resolved_resolution in caps.aspect_ratios_by_resolution
        and resolved_aspect not in caps.aspect_ratios_by_resolution[resolved_resolution]
    ):
        allowed = ", ".join(caps.aspect_ratios_by_resolution[resolved_resolution])
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"1024p (Upscaled) is only available for aspect ratios {allowed} "
                f"(image snapped to {resolved_aspect}). Select a supported ratio or 720p."
            ),
        )

    quote_req = QuoteRequest(
        media_type="video",
        duration_seconds=duration_seconds,  # type: ignore[arg-type]
        resolution=resolved_resolution,  # type: ignore[arg-type]
        engine="ltx" if engine == "ltx" else "wan",
        aspect_ratio=resolved_aspect,
        job_type="image_to_video",
        steps=steps,
    )
    quote = quote_generation(
        db,
        user_id,
        quote_req,
        uses_personal_hf_token=uses_personal_hf,
    )
    if not quote.quota_available:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=QUOTA_EXCEEDED_MESSAGE,
        )
    if not quote.can_afford:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=quote.reason or "Insufficient credits",
        )

    profile = db.scalar(select(Profile).where(Profile.id == user_id))
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User profile not found. Call POST /api/v1/auth/sync first.",
        )
    storage_cap_bytes = get_per_user_storage_cap_bytes(db)
    if profile.storage_used_bytes >= storage_cap_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Free storage cap reached. Delete old media in My Creations before generating more.",
        )

    target_project = _resolve_target_project(db, user_id, project_id)
    normalized_res, vision_verdict = _moderate_uploaded_image_and_prompts(
        db,
        original_prompt=original_prompt,
        negative_prompt=clean_neg,
        prepared_bytes=prepared_bytes,
        prepared_mime=prepared_mime,
        vision_client=vision_client,
        media_type="video",
        enhanced_prompt=clean_enhanced,
    )

    job, remaining_balance, replayed = reserve_generation_credits(
        db,
        user_id=user_id,
        quote_req=quote_req,
        original_prompt=normalized_res.original_prompt,
        idempotency_key=cleaned_key,
        project_id=target_project.id,
        job_type_override="image_to_video",
        uses_personal_hf_token=uses_personal_hf,
    )

    if not replayed:
        try:
            resolved_g1 = round(float(guidance_scale), 2)
            resolved_g2 = round(
                float(
                    guidance_scale_2
                    if guidance_scale_2 is not None
                    else caps.default_guidance_scale_2
                ),
                2,
            )
            _, est_gpu = _hf_gpu_seconds_for_quote(
                quote_req, job_type_override="image_to_video"
            )
            ltx_dims = (
                LTX_RESOLUTION_DIMENSIONS.get(resolved_resolution, {}).get(resolved_aspect)
                if engine == "ltx"
                else None
            )
            job.normalized_prompt = clean_enhanced or normalized_res.normalized_prompt
            job.negative_prompt = clean_neg
            job.detected_language = normalized_res.detected_language
            job.provider_name = caps.provider_name
            job.model_name = caps.model_id
            job.status = "waiting_in_queue"
            job.settings_json = {
                **(job.settings_json or {}),
                "engine": engine,
                "supports_audio": caps.supports_audio,
                "duration_seconds": duration_seconds,
                "resolution": resolved_resolution,
                "aspect_ratio": resolved_aspect,
                **({"width": ltx_dims[0], "height": ltx_dims[1]} if ltx_dims else {}),
                "steps": steps,
                "guidance_scale": resolved_g1,
                "guidance_scale_2": resolved_g2,
                "estimated_gpu_seconds": est_gpu,
                "used_prompt_enhancer": bool(
                    clean_enhanced
                    and clean_enhanced.lower() != normalized_res.normalized_prompt.lower()
                ),
                "literal_normalized_prompt": normalized_res.normalized_prompt,
                "source_width": norm_w,
                "source_height": norm_h,
                "source_mime_type": prepared_mime,
                "confirm_image_rights": True,
                "contains_real_person": vision_verdict.contains_real_person,
                "image_safety_summary": vision_verdict.summary,
                "space_id": caps.model_id,
                "clip_chaining": (engine == "wan" and duration_seconds in (6, 8)),
                "subclip_durations": (
                    [3, 3]
                    if (engine == "wan" and duration_seconds == 6)
                    else (
                        [4, 4]
                        if (engine == "wan" and duration_seconds == 8)
                        else [duration_seconds]
                    )
                ),
            }
            job.updated_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(job)
        except Exception as exc:
            db.rollback()
            refund_failed_job(
                db,
                job_id=job.id,
                user_id=user_id,
                error_message="Failed to enqueue Image-to-Video job. Credits refunded.",
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Could not enqueue Image-to-Video job. Reserved credits were refunded.",
            ) from exc

    serialized = _serialize_jobs(db, [job], storage_service)[0]
    return (
        GenerationCreateResponse(
            job=serialized,
            remaining_balance=remaining_balance,
            replayed=replayed,
        ),
        not replayed,
        prepared_bytes,
    )


def process_image_edit_generation_job(
    job_id: uuid.UUID,
    *,
    session_factory: sessionmaker[Session],
    image_provider: ImageProvider,
    storage_service: StorageService,
    source_image_bytes: bytes,
    source_mime_type: str,
) -> None:
    """Execute a queued Image-to-Image edit via FLUX.2 klein and refund once on failure."""
    start_monotonic = time.monotonic()
    uploaded_path: str | None = None

    with session_factory() as db:
        try:
            job = db.scalar(select(GenerationJob).where(GenerationJob.id == job_id))
            if job is None or job.status not in IN_FLIGHT_STATUSES:
                return

            now = datetime.now(timezone.utc)
            job.status = "generating"
            job.started_at = job.started_at or now
            job.updated_at = now
            db.commit()

            settings_dict = job.settings_json or {}
            aspect_ratio = str(settings_dict.get("aspect_ratio") or "1:1")
            out_w = int(settings_dict.get("width") or 1024)
            out_h = int(settings_dict.get("height") or 1024)
            seed_val = settings_dict.get("seed")
            seed = int(seed_val) if isinstance(seed_val, int) else None

            output = image_provider.edit_image(
                ImageEditInput(
                    original_prompt=job.original_prompt,
                    normalized_prompt=job.normalized_prompt or job.original_prompt,
                    input_image_bytes=source_image_bytes,
                    input_mime_type=source_mime_type,
                    aspect_ratio=aspect_ratio,
                    width=out_w,
                    height=out_h,
                    seed=seed,
                )
            )

            job.status = "saving"
            job.updated_at = datetime.now(timezone.utc)
            db.commit()

            uploaded_path = _persist_generated_asset(
                db,
                job=job,
                media_type="image",
                raw_bytes=output.image_bytes,
                mime_type=output.mime_type,
                object_path=f"users/{job.user_id}/images/{job.id}.{output.file_extension}",
                width=output.width,
                height=output.height,
                duration_seconds=None,
                aspect_ratio=output.aspect_ratio,
                provider_name=output.provider_name,
                model_name=output.model_name,
                start_monotonic=start_monotonic,
                storage_service=storage_service,
            )
        except Exception as exc:
            _handle_worker_exception(
                db,
                job_id=job_id,
                exc=exc,
                uploaded_path=uploaded_path,
                start_monotonic=start_monotonic,
                storage_service=storage_service,
            )


def _run_locked_video_worker(
    job_id: uuid.UUID,
    *,
    session_factory: sessionmaker[Session],
    storage_service: StorageService,
    execute_provider: Callable[
        [
            GenerationJob,
            Callable[[str], None],
            Callable[[int], None],
            Callable[[], None],
            str | None,
        ],
        VideoGenerationOutput,
    ],
    settings: Settings | None = None,
) -> None:
    """Shared sequential ZeroGPU worker wrapper ensuring lock=1, actual GPU usage tracking, and single refund."""
    start_monotonic = time.monotonic()
    uploaded_path: str | None = None
    spent_gpu_seconds = 0
    lock_acquired = _VIDEO_PROVIDER_LOCK.acquire(timeout=VIDEO_QUEUE_WAIT_SECONDS)
    resolved_settings = settings or get_settings()

    def _add_spent_gpu(secs: int) -> None:
        nonlocal spent_gpu_seconds
        spent_gpu_seconds += max(0, int(secs))

    try:
        with session_factory() as db:
            job_type_for_quota = "text_to_video"
            is_personal_hf = False
            personal_hf_token: str | None = None
            try:
                job = db.scalar(select(GenerationJob).where(GenerationJob.id == job_id))
                if job is None or job.status not in IN_FLIGHT_STATUSES:
                    return
                job_type_for_quota = job.job_type
                is_personal_hf = bool(job.uses_personal_hf_token)

                if not lock_acquired:
                    raise ProviderExecutionError(
                        "Video queue timed out waiting for previous job to finish. Credits refunded."
                    )

                if is_personal_hf:
                    try:
                        personal_hf_token = get_user_decrypted_hf_token(
                            db, user_id=job.user_id, settings=resolved_settings
                        )
                    except BYOKCryptoError as exc:
                        raise ProviderExecutionError(
                            "Saved personal Hugging Face token could not be decrypted. "
                            "Please delete and re-save it in Settings. Reserved credits were refunded."
                        ) from exc
                    if not personal_hf_token:
                        raise ProviderExecutionError(
                            "Personal Hugging Face token was removed before processing started. "
                            "Reserved credits were refunded."
                        )

                now = datetime.now(timezone.utc)
                job.status = "waiting_in_queue"
                job.started_at = job.started_at or now
                job.updated_at = now
                db.commit()

                def _on_status(new_status: str) -> None:
                    if new_status not in ("waiting_in_queue", "generating"):
                        return
                    with session_factory() as status_db:
                        target = status_db.scalar(
                            select(GenerationJob).where(GenerationJob.id == job_id)
                        )
                        if target and target.status in ("preparing_prompt", "waiting_in_queue"):
                            target.status = new_status
                            target.updated_at = datetime.now(timezone.utc)
                            status_db.commit()

                def _touch_heartbeat() -> None:
                    with session_factory() as beat_db:
                        target = beat_db.scalar(
                            select(GenerationJob).where(GenerationJob.id == job_id)
                        )
                        if target and target.status in IN_FLIGHT_STATUSES:
                            target.updated_at = datetime.now(timezone.utc)
                            beat_db.commit()

                job.status = "generating"
                job.updated_at = datetime.now(timezone.utc)
                db.commit()

                infer_start = time.monotonic()
                output = execute_provider(
                    job, _on_status, _add_spent_gpu, _touch_heartbeat, personal_hf_token
                )
                if spent_gpu_seconds == 0:
                    spent_gpu_seconds = (
                        int(output.gpu_seconds_used)
                        if output.gpu_seconds_used is not None
                        else max(1, int(round(time.monotonic() - infer_start)))
                    )
                if spent_gpu_seconds > 0 and not is_personal_hf:
                    record_hf_gpu_seconds_usage(
                        db,
                        category=job.job_type,
                        gpu_seconds=spent_gpu_seconds,
                    )

                job.status = "saving"
                job.updated_at = datetime.now(timezone.utc)
                db.commit()

                uploaded_path = _persist_generated_asset(
                    db,
                    job=job,
                    media_type="video",
                    raw_bytes=output.video_bytes,
                    mime_type=output.mime_type,
                    object_path=f"users/{job.user_id}/videos/{job.id}.{output.file_extension}",
                    width=output.width,
                    height=output.height,
                    duration_seconds=output.duration_seconds,
                    aspect_ratio=output.aspect_ratio,
                    provider_name=output.provider_name,
                    model_name=output.model_name,
                    start_monotonic=start_monotonic,
                    storage_service=storage_service,
                )
            except Exception as exc:
                if spent_gpu_seconds > 0 and not is_personal_hf:
                    try:
                        record_hf_gpu_seconds_usage(
                            db,
                            category=job_type_for_quota,
                            gpu_seconds=spent_gpu_seconds,
                        )
                    except Exception:
                        pass
                _handle_worker_exception(
                    db,
                    job_id=job_id,
                    exc=exc,
                    uploaded_path=uploaded_path,
                    start_monotonic=start_monotonic,
                    storage_service=storage_service,
                    uses_personal_hf_token=is_personal_hf,
                    scrub_token=personal_hf_token,
                )
    finally:
        if lock_acquired:
            _VIDEO_PROVIDER_LOCK.release()


def _execute_chained_second_clip_and_join(
    *,
    job: GenerationJob,
    clip1_output: VideoGenerationOutput,
    half_duration: int,
    total_duration: int,
    resolution: str,
    video_i2v_provider: VideoProvider | None,
    has_personal_token: bool = False,
    on_status: Callable[[str], None],
    add_spent_gpu: Callable[[int], None],
    touch_heartbeat: Callable[[], None],
) -> VideoGenerationOutput:
    """
    Extend Clip 1 (3s or 4s) to 6s or 8s without slowing or looping:
    extract Clip 1's last frame -> generate Clip 2 via I2V -> join with ffmpeg.
    """
    if not _provider_configured_for_user(
        video_i2v_provider, has_personal_token=has_personal_token
    ):
        raise ProviderNotConfiguredError(
            "Image-to-Video Space is unavailable for multi-clip 6s/8s video chaining."
        )

    touch_heartbeat()
    last_frame_png = extract_last_frame_png(clip1_output.video_bytes)

    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            delete=False, suffix=".png", prefix=f"novavideo_chain_{job.id}_"
        ) as tmp_file:
            tmp_file.write(last_frame_png)
            tmp_path = tmp_file.name

        settings_dict = job.settings_json or {}
        steps = int(settings_dict.get("steps") or 4)
        guidance_scale = float(settings_dict.get("guidance_scale") or 1.0)
        guidance_scale_2 = float(
            settings_dict["guidance_scale_2"]
            if settings_dict.get("guidance_scale_2") is not None
            else 1.0
        )

        clip2_start = time.monotonic()
        clip2_output = video_i2v_provider.generate_image_to_video(
            VideoGenerationInput(
                original_prompt=job.original_prompt,
                normalized_prompt=job.normalized_prompt or job.original_prompt,
                negative_prompt=job.negative_prompt,
                duration_seconds=half_duration,
                resolution=resolution,
                aspect_ratio=clip1_output.aspect_ratio,
                source_image_path=tmp_path,
                steps=steps,
                guidance_scale=guidance_scale,
                guidance_scale_2=guidance_scale_2,
            ),
            on_status=on_status,
        )
        gpu2 = (
            int(clip2_output.gpu_seconds_used)
            if clip2_output.gpu_seconds_used is not None
            else max(1, int(round(time.monotonic() - clip2_start)))
        )
        add_spent_gpu(gpu2)
    finally:
        if tmp_path:
            try:
                Path(tmp_path).unlink(missing_ok=True)
            except OSError:
                pass

    joined_bytes, parsed_dur = join_mp4_clips(
        clip1_output.video_bytes,
        clip2_output.video_bytes,
        target_width=clip1_output.width,
        target_height=clip1_output.height,
    )
    final_duration = float(parsed_dur) if parsed_dur and parsed_dur >= (total_duration - 1.0) else float(total_duration)
    return VideoGenerationOutput(
        video_bytes=joined_bytes,
        mime_type="video/mp4",
        file_extension="mp4",
        width=clip1_output.width,
        height=clip1_output.height,
        duration_seconds=round(final_duration, 2),
        aspect_ratio=clip1_output.aspect_ratio,
        provider_name=clip1_output.provider_name,
        model_name=f"{clip1_output.model_name} + {clip2_output.model_name}",
        gpu_seconds_used=None,
    )


def process_video_generation_job(
    job_id: uuid.UUID,
    *,
    session_factory: sessionmaker[Session],
    video_provider: VideoProvider,
    storage_service: StorageService,
    video_i2v_provider: VideoProvider | None = None,
    ltx_video_provider: VideoProvider | None = None,
    settings: Settings | None = None,
) -> None:
    """
    Execute a queued Text-to-Video job strictly one provider job at a time via
    _VIDEO_PROVIDER_LOCK (supporting Wan 3s/4s/6s/8s and LTX-2.3 2s/3s/4s w/ native audio).
    """

    def _exec(
        job: GenerationJob,
        on_status: Callable[[str], None],
        add_spent_gpu: Callable[[int], None],
        touch_heartbeat: Callable[[], None],
        personal_hf_token: str | None,
    ) -> VideoGenerationOutput:
        settings_dict = job.settings_json or {}
        engine = str(settings_dict.get("engine") or "wan")
        total_duration = int(settings_dict.get("duration_seconds") or 4)
        resolution = str(settings_dict.get("resolution") or "480p")
        aspect_ratio = str(settings_dict.get("aspect_ratio") or "16:9")
        steps = int(settings_dict.get("steps") or 4)
        guidance_scale = float(settings_dict.get("guidance_scale") or 1.0)
        guidance_scale_2 = float(
            settings_dict["guidance_scale_2"]
            if settings_dict.get("guidance_scale_2") is not None
            else 1.0
        )

        active_provider = (
            ltx_video_provider
            if (engine == "ltx" and ltx_video_provider is not None)
            else video_provider
        )
        bound_provider = _bind_hf_token_for_job(
            active_provider,
            personal_hf_token=personal_hf_token,
            requires_personal=bool(job.uses_personal_hf_token),
        )
        if bound_provider is None:
            raise ProviderNotConfiguredError("AI generation provider is not configured yet.")

        is_chained = engine == "wan" and total_duration in (6, 8)
        clip1_duration = total_duration // 2 if is_chained else total_duration

        clip1_start = time.monotonic()
        clip1_output = bound_provider.generate_video(
            VideoGenerationInput(
                original_prompt=job.original_prompt,
                normalized_prompt=job.normalized_prompt or job.original_prompt,
                negative_prompt=job.negative_prompt,
                duration_seconds=clip1_duration,
                resolution=resolution,
                aspect_ratio=aspect_ratio,
                steps=steps,
                guidance_scale=guidance_scale,
                guidance_scale_2=guidance_scale_2,
                include_audio=(engine == "ltx"),
            ),
            on_status=on_status,
        )
        gpu1 = (
            int(clip1_output.gpu_seconds_used)
            if clip1_output.gpu_seconds_used is not None
            else max(1, int(round(time.monotonic() - clip1_start)))
        )
        add_spent_gpu(gpu1)

        if not is_chained:
            return clip1_output

        bound_i2v_provider = video_i2v_provider
        if job.uses_personal_hf_token:
            with session_factory() as check_db:
                try:
                    latest_personal = get_user_decrypted_hf_token(
                        check_db,
                        user_id=job.user_id,
                        settings=(settings or get_settings()),
                    )
                except BYOKCryptoError as exc:
                    raise ProviderExecutionError(
                        "Saved personal Hugging Face token could not be decrypted. "
                        "Please delete and re-save it in Settings. Reserved credits were refunded."
                    ) from exc
            bound_i2v_provider = _bind_hf_token_for_job(
                video_i2v_provider,
                personal_hf_token=latest_personal,
                requires_personal=True,
            )

        return _execute_chained_second_clip_and_join(
            job=job,
            clip1_output=clip1_output,
            half_duration=clip1_duration,
            total_duration=total_duration,
            resolution=resolution,
            video_i2v_provider=bound_i2v_provider,
            has_personal_token=bool(job.uses_personal_hf_token),
            on_status=on_status,
            add_spent_gpu=add_spent_gpu,
            touch_heartbeat=touch_heartbeat,
        )

    _run_locked_video_worker(
        job_id,
        session_factory=session_factory,
        storage_service=storage_service,
        execute_provider=_exec,
        settings=settings,
    )


def process_video_i2v_generation_job(
    job_id: uuid.UUID,
    *,
    session_factory: sessionmaker[Session],
    video_i2v_provider: VideoProvider,
    storage_service: StorageService,
    source_image_bytes: bytes,
    ltx_video_provider: VideoProvider | None = None,
    settings: Settings | None = None,
) -> None:
    """
    Execute a queued Image-to-Video job strictly one provider job at a time via
    _VIDEO_PROVIDER_LOCK (supporting Wan 3s/4s/6s/8s and LTX-2.3 2s/3s/4s w/ native audio).
    """

    def _exec(
        job: GenerationJob,
        on_status: Callable[[str], None],
        add_spent_gpu: Callable[[int], None],
        touch_heartbeat: Callable[[], None],
        personal_hf_token: str | None,
    ) -> VideoGenerationOutput:
        settings_dict = job.settings_json or {}
        engine = str(settings_dict.get("engine") or "wan")
        total_duration = int(settings_dict.get("duration_seconds") or 4)
        resolution = str(settings_dict.get("resolution") or "480p")
        aspect_ratio = str(settings_dict.get("aspect_ratio") or "16:9")
        steps = int(settings_dict.get("steps") or 4)
        guidance_scale = float(settings_dict.get("guidance_scale") or 1.0)
        guidance_scale_2 = float(
            settings_dict["guidance_scale_2"]
            if settings_dict.get("guidance_scale_2") is not None
            else 1.0
        )

        active_provider = (
            ltx_video_provider
            if (engine == "ltx" and ltx_video_provider is not None)
            else video_i2v_provider
        )
        bound_provider = _bind_hf_token_for_job(
            active_provider,
            personal_hf_token=personal_hf_token,
            requires_personal=bool(job.uses_personal_hf_token),
        )
        if bound_provider is None:
            raise ProviderNotConfiguredError("Image-to-Video provider is not configured yet.")

        is_chained = engine == "wan" and total_duration in (6, 8)
        clip1_duration = total_duration // 2 if is_chained else total_duration

        tmp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                delete=False, suffix=".png", prefix=f"novavideo_i2v_{job_id}_"
            ) as tmp_file:
                tmp_file.write(source_image_bytes)
                tmp_path = tmp_file.name

            clip1_start = time.monotonic()
            clip1_output = bound_provider.generate_image_to_video(
                VideoGenerationInput(
                    original_prompt=job.original_prompt,
                    normalized_prompt=job.normalized_prompt or job.original_prompt,
                    negative_prompt=job.negative_prompt,
                    duration_seconds=clip1_duration,
                    resolution=resolution,
                    aspect_ratio=aspect_ratio,
                    source_image_path=tmp_path,
                    steps=steps,
                    guidance_scale=guidance_scale,
                    guidance_scale_2=guidance_scale_2,
                    include_audio=(engine == "ltx"),
                ),
                on_status=on_status,
            )
            gpu1 = (
                int(clip1_output.gpu_seconds_used)
                if clip1_output.gpu_seconds_used is not None
                else max(1, int(round(time.monotonic() - clip1_start)))
            )
            add_spent_gpu(gpu1)
        finally:
            if tmp_path:
                try:
                    Path(tmp_path).unlink(missing_ok=True)
                except OSError:
                    pass

        if not is_chained:
            return clip1_output

        bound_i2v_provider = video_i2v_provider
        if job.uses_personal_hf_token:
            with session_factory() as check_db:
                try:
                    latest_personal = get_user_decrypted_hf_token(
                        check_db,
                        user_id=job.user_id,
                        settings=(settings or get_settings()),
                    )
                except BYOKCryptoError as exc:
                    raise ProviderExecutionError(
                        "Saved personal Hugging Face token could not be decrypted. "
                        "Please delete and re-save it in Settings. Reserved credits were refunded."
                    ) from exc
            bound_i2v_provider = _bind_hf_token_for_job(
                video_i2v_provider,
                personal_hf_token=latest_personal,
                requires_personal=True,
            )

        return _execute_chained_second_clip_and_join(
            job=job,
            clip1_output=clip1_output,
            half_duration=clip1_duration,
            total_duration=total_duration,
            resolution=resolution,
            video_i2v_provider=bound_i2v_provider,
            has_personal_token=bool(job.uses_personal_hf_token),
            on_status=on_status,
            add_spent_gpu=add_spent_gpu,
            touch_heartbeat=touch_heartbeat,
        )

    _run_locked_video_worker(
        job_id,
        session_factory=session_factory,
        storage_service=storage_service,
        execute_provider=_exec,
        settings=settings,
    )


def fail_stale_jobs(
    db: Session,
    *,
    user_id: uuid.UUID | None = None,
    timeout_seconds: int | None = None,
    now: datetime | None = None,
) -> int:
    """Timeout stuck in-flight jobs per media type, mark failed, and refund once."""
    current_time = _to_utc(now) if now else datetime.now(timezone.utc)

    filters = [GenerationJob.status.in_(IN_FLIGHT_STATUSES)]
    if user_id is not None:
        filters.append(GenerationJob.user_id == user_id)

    in_flight = list(db.scalars(select(GenerationJob).where(*filters)))
    refunded_count = 0
    for job in in_flight:
        limit_secs = (
            timeout_seconds
            if timeout_seconds is not None
            else (
                (
                    VIDEO_CHAINED_JOB_TIMEOUT_SECONDS
                    if isinstance(job.settings_json, dict) and job.settings_json.get("clip_chaining")
                    else VIDEO_JOB_TIMEOUT_SECONDS
                )
                if job.job_type in VIDEO_JOB_TYPES
                else IMAGE_JOB_TIMEOUT_SECONDS
            )
        )
        cutoff = current_time - timedelta(seconds=limit_secs)
        if _to_utc(job.updated_at) < cutoff:
            _, _, applied = refund_failed_job(
                db,
                job_id=job.id,
                user_id=user_id,
                error_message="Generation job timed out on worker. Reserved credits were refunded.",
                now=current_time,
            )
            if applied:
                refunded_count += 1
    return refunded_count


def recover_interrupted_jobs(db: Session, now: datetime | None = None) -> int:
    """Recover on server restart: mark leftover in-flight jobs as failed and refund once."""
    current_time = _to_utc(now) if now else datetime.now(timezone.utc)
    interrupted_ids = list(
        db.scalars(
            select(GenerationJob.id).where(GenerationJob.status.in_(IN_FLIGHT_STATUSES))
        )
    )
    recovered = 0
    for job_id in interrupted_ids:
        _, _, applied = refund_failed_job(
            db,
            job_id=job_id,
            error_message="Server restarted before generation completed. Credits refunded.",
            now=current_time,
        )
        if applied:
            recovered += 1
    return recovered


def cancel_generation_job(
    db: Session,
    *,
    user_id: uuid.UUID,
    job_id: uuid.UUID,
    storage_service: StorageService,
) -> GenerationStatusResponse:
    """Cancel a queued job owned by user before saving/completion and refund once."""
    job = db.scalar(
        select(GenerationJob).where(
            GenerationJob.id == job_id,
            GenerationJob.user_id == user_id,
        )
    )
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Generation job not found.",
        )

    if job.status in ("completed", "failed", "cancelled"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Generation job is already finished and cannot be cancelled.",
        )
    if job.status in ("generating", "saving"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Job is currently running on the AI provider and cannot be cancelled mid-flight.",
        )

    cancelled_job, _, _ = refund_failed_job(
        db,
        job_id=job.id,
        user_id=user_id,
        error_message="Cancelled by user while waiting in queue. Credits refunded.",
        target_status="cancelled",
    )
    serialized = _serialize_jobs(db, [cancelled_job], storage_service)[0]
    return GenerationStatusResponse(job=serialized)


def list_generation_jobs(
    db: Session,
    *,
    user_id: uuid.UUID,
    media_type: str = "all",
    status_filter: str = "all",
    limit: int = 30,
    offset: int = 0,
    storage_service: StorageService,
) -> GenerationListResponse:
    fail_stale_jobs(db, user_id=user_id)

    filters = [GenerationJob.user_id == user_id]
    if media_type == "image":
        filters.append(GenerationJob.job_type.in_(IMAGE_JOB_TYPES))
    elif media_type == "video":
        filters.append(GenerationJob.job_type.in_(VIDEO_JOB_TYPES))

    normalized_status = status_filter.strip().lower()
    if normalized_status and normalized_status != "all":
        if normalized_status == "processing":
            filters.append(GenerationJob.status.in_(IN_FLIGHT_STATUSES))
        else:
            filters.append(GenerationJob.status == normalized_status)

    total = int(db.scalar(select(func.count(GenerationJob.id)).where(*filters)) or 0)
    rows = list(
        db.scalars(
            select(GenerationJob)
            .where(*filters)
            .order_by(GenerationJob.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    )
    items = _serialize_jobs(db, rows, storage_service)
    return GenerationListResponse(items=items, total=total, limit=limit, offset=offset)


def get_generation_job(
    db: Session,
    *,
    user_id: uuid.UUID,
    job_id: uuid.UUID,
    storage_service: StorageService,
) -> GenerationStatusResponse:
    fail_stale_jobs(db, user_id=user_id)

    job = db.scalar(
        select(GenerationJob).where(
            GenerationJob.id == job_id,
            GenerationJob.user_id == user_id,
        )
    )
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Generation job not found.",
        )

    serialized = _serialize_jobs(db, [job], storage_service)[0]
    return GenerationStatusResponse(job=serialized)


def list_media_assets(
    db: Session,
    *,
    user_id: uuid.UUID,
    media_type: str = "all",
    limit: int = 30,
    offset: int = 0,
    storage_service: StorageService,
) -> MediaListResponse:
    filters = [MediaAsset.user_id == user_id]
    if media_type in ("image", "video"):
        filters.append(MediaAsset.media_type == media_type)

    total = int(db.scalar(select(func.count(MediaAsset.id)).where(*filters)) or 0)
    assets = list(
        db.scalars(
            select(MediaAsset)
            .where(*filters)
            .order_by(MediaAsset.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    )
    signed_urls = _batch_sign_assets(assets, storage_service)
    profile = db.scalar(select(Profile).where(Profile.id == user_id))
    cap_bytes = get_per_user_storage_cap_bytes(db)

    return MediaListResponse(
        items=[_to_media_out(a, signed_urls) for a in assets],
        total=total,
        limit=limit,
        offset=offset,
        storage_used_bytes=int(profile.storage_used_bytes if profile else 0),
        storage_cap_bytes=cap_bytes,
    )


def get_media_asset(
    db: Session,
    *,
    user_id: uuid.UUID,
    media_id: uuid.UUID,
    storage_service: StorageService,
) -> MediaAssetOut:
    asset = db.scalar(
        select(MediaAsset).where(
            MediaAsset.id == media_id,
            MediaAsset.user_id == user_id,
        )
    )
    if asset is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Media asset not found.",
        )
    signed_urls = _batch_sign_assets([asset], storage_service)
    return _to_media_out(asset, signed_urls)


def get_media_download(
    db: Session,
    *,
    user_id: uuid.UUID,
    media_id: uuid.UUID,
    storage_service: StorageService,
) -> MediaDownloadResponse:
    asset = db.scalar(
        select(MediaAsset).where(
            MediaAsset.id == media_id,
            MediaAsset.user_id == user_id,
        )
    )
    if asset is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Media asset not found.",
        )

    default_ext = "mp4" if asset.media_type == "video" else "png"
    ext = asset.storage_path.rsplit(".", 1)[-1] if "." in asset.storage_path else default_ext
    filename = f"novavideo-{str(asset.id)[:8]}.{ext}"
    try:
        signed_url, expires_at = storage_service.create_signed_url(
            asset.storage_path,
            expires_in=300,
            download_filename=filename,
        )
    except StorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    return MediaDownloadResponse(
        media_id=asset.id,
        download_url=signed_url,
        filename=filename,
        mime_type=asset.mime_type,
        expires_at=expires_at,
    )


def delete_media_asset(
    db: Session,
    *,
    user_id: uuid.UUID,
    media_id: uuid.UUID,
    storage_service: StorageService,
) -> MediaDeleteResponse:
    asset = db.scalar(
        select(MediaAsset)
        .where(MediaAsset.id == media_id, MediaAsset.user_id == user_id)
        .with_for_update()
    )
    if asset is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Media asset not found.",
        )

    try:
        storage_service.delete_object(asset.storage_path)
    except StorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    profile = db.scalar(
        select(Profile).where(Profile.id == user_id).with_for_update()
    )
    reclaimed = int(asset.file_size_bytes or 0)
    db.delete(asset)

    new_used = 0
    if profile is not None:
        new_used = max(0, int(profile.storage_used_bytes) - reclaimed)
        profile.storage_used_bytes = new_used
        profile.updated_at = datetime.now(timezone.utc)

    db.commit()
    return MediaDeleteResponse(deleted_id=media_id, storage_used_bytes=new_used)


def report_media_asset(
    db: Session,
    *,
    user_id: uuid.UUID,
    media_id: uuid.UUID,
    reason: str,
    storage_service: StorageService,
) -> MediaAssetOut:
    cleaned_reason = reason.strip()
    if len(cleaned_reason) < 3:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Report reason must be at least 3 characters.",
        )

    asset = db.scalar(
        select(MediaAsset).where(
            MediaAsset.id == media_id,
            MediaAsset.user_id == user_id,
        )
    )
    if asset is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Media asset not found.",
        )

    asset.is_reported = True
    asset.report_reason = cleaned_reason
    asset.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(asset)

    signed_urls = _batch_sign_assets([asset], storage_service)
    return _to_media_out(asset, signed_urls)
