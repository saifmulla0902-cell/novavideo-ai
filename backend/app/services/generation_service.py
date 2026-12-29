from datetime import datetime, timedelta, timezone
import logging
import time
import uuid

from fastapi import Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.db.models import GenerationJob, MediaAsset, Profile, Project, SystemSetting
from app.db.session import _get_session_factory
from app.providers.base import (
    ImageGenerationInput,
    ImageProvider,
    ProviderError,
    ProviderNotConfiguredError,
    ProviderQuotaError,
)
from app.providers.cloudflare import CloudflareImageProvider
from app.schemas.credits import QuoteRequest
from app.schemas.generations import (
    GenerationCreateResponse,
    GenerationJobOut,
    GenerationListResponse,
    GenerationStatusResponse,
    ImageCapabilitiesResponse,
    ImageGenerationRequest,
    MediaAssetOut,
    MediaDeleteResponse,
    MediaDownloadResponse,
    MediaListResponse,
)
from app.services.credit_service import (
    IMAGE_JOB_TYPES,
    QUOTA_EXCEEDED_MESSAGE,
    VIDEO_JOB_TYPES,
    quote_generation,
    refund_failed_job,
    reserve_generation_credits,
)
from app.services.moderation_service import enforce_prompt_safety
from app.services.prompt_service import clean_prompt_text, normalize_prompt
from app.services.storage_service import (
    StorageCapExceededError,
    StorageError,
    StorageService,
    SupabaseStorageService,
)

logger = logging.getLogger(__name__)

DEFAULT_PER_USER_STORAGE_CAP_BYTES = 52_428_800  # 50 MB
IMAGE_JOB_TIMEOUT_SECONDS = 180
IN_FLIGHT_STATUSES = ("preparing_prompt", "waiting_in_queue", "generating", "saving")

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
            "Cloudflare Workers AI image provider is ready."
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
                f"Connected model ({caps.model_id}) supports aspect ratios "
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

    original_prompt = clean_prompt_text(payload.prompt)

    # Fast idempotency replay before hitting provider text/moderation endpoints
    scoped_key = f"{user_id}:{cleaned_key}"
    existing_job = db.scalar(
        select(GenerationJob).where(GenerationJob.idempotency_key == scoped_key)
    )
    if existing_job is not None:
        from app.db.models import CreditWallet

        wallet = db.scalar(
            select(CreditWallet).where(
                CreditWallet.user_id == user_id,
                CreditWallet.wallet_type == "image",
            )
        )
        serialized = _serialize_jobs(db, [existing_job], storage_service)[0]
        return (
            GenerationCreateResponse(
                job=serialized,
                remaining_balance=int(wallet.balance if wallet else 0),
                replayed=True,
            ),
            False,
        )

    # Check app-wide daily quota and wallet balance before spending LLM Neurons
    quote_req = QuoteRequest(media_type="image", quality=payload.quality)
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

    # Check per-user private storage cap before generating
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

    target_project = _resolve_target_project(db, user_id, payload.project_id)

    # Language detection, normalization, and content safety checks (no credits deducted on rejection)
    text_client = image_provider if hasattr(image_provider, "run_text_chat") else None
    mod_client = image_provider if hasattr(image_provider, "run_moderation_check") else None
    try:
        normalized_res = normalize_prompt(original_prompt, ai_client=text_client)  # type: ignore[arg-type]
        enforce_prompt_safety(
            original_prompt=normalized_res.original_prompt,
            normalized_prompt=normalized_res.normalized_prompt,
            ai_client=mod_client,  # type: ignore[arg-type]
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
            steps = 8 if payload.quality == "high_quality" else 4
            job.normalized_prompt = normalized_res.normalized_prompt
            job.detected_language = normalized_res.detected_language
            job.provider_name = caps.provider_name
            job.model_name = caps.model_id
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


def process_image_generation_job(
    job_id: uuid.UUID,
    *,
    session_factory: sessionmaker[Session],
    image_provider: ImageProvider,
    storage_service: StorageService,
) -> None:
    """
    Execute a queued Text-to-Image job inside FastAPI's background worker, updating
    genuine database statuses and saving private cloud media or refunding once on failure.
    """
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

            profile = db.scalar(
                select(Profile)
                .where(Profile.id == job.user_id)
                .with_for_update()
            )
            if profile is None:
                raise StorageError("User profile disappeared while saving generated media.")

            storage_cap_bytes = get_per_user_storage_cap_bytes(db)
            file_size = len(output.image_bytes)
            if profile.storage_used_bytes + file_size > storage_cap_bytes:
                raise StorageCapExceededError(
                    "Free storage cap (50 MB) reached. Delete old media in My Creations before generating more."
                )

            object_path = f"users/{job.user_id}/images/{job.id}.{output.file_extension}"
            uploaded_path = storage_service.upload_bytes(
                object_path,
                output.image_bytes,
                output.mime_type,
            )

            completed_now = datetime.now(timezone.utc)
            elapsed_ms = max(1, int((time.monotonic() - start_monotonic) * 1000))

            asset = MediaAsset(
                user_id=job.user_id,
                job_id=job.id,
                project_id=job.project_id,
                media_type="image",
                storage_bucket=storage_service.bucket_name,
                storage_path=uploaded_path,
                mime_type=output.mime_type,
                file_size_bytes=file_size,
                width=output.width,
                height=output.height,
                duration_seconds=None,
                aspect_ratio=output.aspect_ratio,
                prompt_snapshot=job.original_prompt,
                settings_snapshot={
                    **settings_dict,
                    "normalized_prompt": job.normalized_prompt,
                    "detected_language": job.detected_language,
                    "provider_name": output.provider_name,
                    "model_name": output.model_name,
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

        except Exception as exc:
            db.rollback()
            if uploaded_path is not None:
                try:
                    storage_service.delete_object(uploaded_path)
                except StorageError as cleanup_exc:
                    logger.warning("Orphan object cleanup failed for %s: %s", uploaded_path, cleanup_exc)

            if isinstance(exc, ProviderQuotaError):
                error_msg = QUOTA_EXCEEDED_MESSAGE
            elif isinstance(exc, (ProviderNotConfiguredError, ProviderError, StorageError)):
                error_msg = str(exc)
            else:
                logger.exception("Unexpected error processing image generation job %s", job_id)
                error_msg = "Unexpected server error during image generation. Reserved credits refunded."

            elapsed_ms = max(0, int((time.monotonic() - start_monotonic) * 1000))
            failed_job, _, _ = refund_failed_job(
                db,
                job_id=job_id,
                error_message=error_msg,
            )
            if failed_job.duration_ms is None:
                failed_job.duration_ms = elapsed_ms
                db.commit()


def fail_stale_jobs(
    db: Session,
    *,
    user_id: uuid.UUID | None = None,
    timeout_seconds: int = IMAGE_JOB_TIMEOUT_SECONDS,
    now: datetime | None = None,
) -> int:
    """Timeout stuck in-flight jobs, mark failed, and issue a single exact refund."""
    current_time = _to_utc(now) if now else datetime.now(timezone.utc)
    cutoff = current_time - timedelta(seconds=timeout_seconds)

    filters = [
        GenerationJob.status.in_(IN_FLIGHT_STATUSES),
        GenerationJob.updated_at < cutoff,
    ]
    if user_id is not None:
        filters.append(GenerationJob.user_id == user_id)

    stale_ids = list(db.scalars(select(GenerationJob.id).where(*filters)))
    refunded_count = 0
    for stale_id in stale_ids:
        _, _, applied = refund_failed_job(
            db,
            job_id=stale_id,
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

    ext = asset.storage_path.rsplit(".", 1)[-1] if "." in asset.storage_path else "png"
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
