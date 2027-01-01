from datetime import datetime, timezone
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.security import AuthenticatedUser
from app.db.models import (
    CreditLedger,
    CreditWallet,
    GenerationJob,
    MediaAsset,
    PricingSetting,
    Profile,
    SystemSetting,
    UserRole,
)
from app.providers.base import ImageProvider, VideoProvider
from app.schemas.admin import (
    AdminCreditAdjustRequest,
    AdminCreditAdjustResponse,
    AdminJobListResponse,
    AdminJobRefundResponse,
    AdminJobRowOut,
    AdminLimitsUpdateRequest,
    AdminOverviewResponse,
    AdminPricingUpdateRequest,
    AdminProviderStatusOut,
    AdminSettingsResponse,
    AdminSystemLimitsOut,
    AdminUserListResponse,
    AdminUserRowOut,
)
from app.schemas.credits import CreditLedgerEntryOut, PricingItemOut
from app.services.credit_service import (
    IMAGE_JOB_TYPES,
    VIDEO_JOB_TYPES,
    _count_daily_generations,
    _dialect_write_guard,
    _get_daily_limit,
    ensure_missing_default_pricing,
    get_cf_neuron_limit,
    get_cf_neuron_usage,
    get_hf_gpu_seconds_limit,
    get_hf_gpu_seconds_usage,
    refund_failed_job,
)
from app.services.generation_service import (
    IN_FLIGHT_STATUSES,
    _VIDEO_PROVIDER_LOCK,
    get_per_user_storage_cap_bytes,
)
from app.services.storage_service import StorageService

FREE_BUCKET_BUDGET_BYTES = 1_073_741_824  # 1 GB free Supabase Storage budget


def _summarize_job_types(
    db: Session,
    job_types: tuple[str, ...],
) -> tuple[int, int, int | None]:
    rows = db.execute(
        select(GenerationJob.status, func.count(GenerationJob.id))
        .where(GenerationJob.job_type.in_(job_types))
        .group_by(GenerationJob.status)
    ).all()
    counts = {st: int(cnt) for st, cnt in rows}
    avg_dur = db.scalar(
        select(func.avg(GenerationJob.duration_ms)).where(
            GenerationJob.job_type.in_(job_types),
            GenerationJob.status == "completed",
            GenerationJob.duration_ms.is_not(None),
        )
    )
    avg_ms = int(round(float(avg_dur))) if avg_dur is not None else None
    return counts.get("completed", 0), counts.get("failed", 0), avg_ms


def get_admin_overview(
    db: Session,
    *,
    image_provider: ImageProvider,
    video_provider: VideoProvider,
    storage_service: StorageService,
) -> AdminOverviewResponse:
    """Compute real database and provider status metrics without running AI calls."""
    now = datetime.now(timezone.utc)

    total_users = int(db.scalar(select(func.count(Profile.id))) or 0)
    total_storage_used = int(
        db.scalar(select(func.coalesce(func.sum(Profile.storage_used_bytes), 0))) or 0
    )

    job_status_rows = db.execute(
        select(GenerationJob.status, func.count(GenerationJob.id)).group_by(
            GenerationJob.status
        )
    ).all()
    status_counts = {st: int(cnt) for st, cnt in job_status_rows}

    total_generations = sum(status_counts.values())
    completed_jobs = status_counts.get("completed", 0)
    failed_jobs = status_counts.get("failed", 0)
    cancelled_jobs = status_counts.get("cancelled", 0)
    active_jobs = sum(status_counts.get(st, 0) for st in IN_FLIGHT_STATUSES)

    media_rows = db.execute(
        select(MediaAsset.media_type, func.count(MediaAsset.id)).group_by(
            MediaAsset.media_type
        )
    ).all()
    media_counts = {mt: int(cnt) for mt, cnt in media_rows}
    total_images = media_counts.get("image", 0)
    total_videos = media_counts.get("video", 0)

    daily_image_used = _count_daily_generations(db, "image", now)
    daily_image_limit = _get_daily_limit(db, "image")
    daily_video_used = _count_daily_generations(db, "video", now)
    daily_video_limit = _get_daily_limit(db, "video")
    daily_cf_neurons_used, _ = get_cf_neuron_usage(db, now=now)
    daily_cf_neuron_limit = get_cf_neuron_limit(db)
    daily_hf_gpu_seconds_used, _ = get_hf_gpu_seconds_usage(db, now=now)
    daily_hf_gpu_seconds_limit = get_hf_gpu_seconds_limit(db)
    per_user_cap = get_per_user_storage_cap_bytes(db)

    img_completed, img_failed, img_avg_ms = _summarize_job_types(db, IMAGE_JOB_TYPES)
    vid_completed, vid_failed, vid_avg_ms = _summarize_job_types(db, VIDEO_JOB_TYPES)

    video_worker_busy = _VIDEO_PROVIDER_LOCK.locked()
    img_caps = image_provider.capabilities()
    vid_caps = video_provider.capabilities()
    img_configured = image_provider.is_configured()
    vid_configured = video_provider.is_configured()
    storage_configured = storage_service.is_configured()

    providers = [
        AdminProviderStatusOut(
            kind="image",
            provider_name=img_caps.provider_name,
            model_or_target=img_caps.model_id,
            is_configured=img_configured,
            status_label="Ready" if img_configured else "Unconfigured",
            detail=(
                "Cloudflare Workers AI REST endpoint configured (FLUX.1 schnell + prompt assistant)."
                if img_configured
                else "Missing CLOUDFLARE_ACCOUNT_ID or CLOUDFLARE_API_TOKEN."
            ),
            completed_jobs=img_completed,
            failed_jobs=img_failed,
            avg_duration_ms=img_avg_ms,
        ),
        AdminProviderStatusOut(
            kind="video",
            provider_name=vid_caps.provider_name,
            model_or_target=vid_caps.model_id,
            is_configured=vid_configured,
            status_label=(
                "Busy (1 GPU job running)"
                if video_worker_busy
                else ("Ready (Idle)" if vid_configured else "Unconfigured")
            ),
            detail=(
                f"ZeroGPU queue worker concurrency=1 across Wan 2.2 (T2V/I2V 480p, 3s/4s/6s/8s) "
                f"& LTX-2.3 (2s/3s/4s Audio, 512p/720p/1024p Upscaled) sharing {daily_hf_gpu_seconds_limit}s/day budget."
                if vid_configured
                else "Missing HF_TOKEN or HF_VIDEO_SPACE."
            ),
            completed_jobs=vid_completed,
            failed_jobs=vid_failed,
            avg_duration_ms=vid_avg_ms,
        ),
        AdminProviderStatusOut(
            kind="storage",
            provider_name="supabase_storage",
            model_or_target=storage_service.bucket_name,
            is_configured=storage_configured,
            status_label="Ready" if storage_configured else "Unconfigured",
            detail=(
                "Private bucket storing user-owned PNG/MP4 assets via signed URLs."
                if storage_configured
                else "Private Supabase Storage credentials incomplete."
            ),
            completed_jobs=total_images + total_videos,
            failed_jobs=0,
            avg_duration_ms=None,
        ),
    ]

    return AdminOverviewResponse(
        total_users=total_users,
        total_generations=total_generations,
        completed_jobs=completed_jobs,
        failed_jobs=failed_jobs,
        cancelled_jobs=cancelled_jobs,
        active_jobs=active_jobs,
        total_media_assets=total_images + total_videos,
        total_images=total_images,
        total_videos=total_videos,
        total_storage_used_bytes=total_storage_used,
        storage_budget_bytes=FREE_BUCKET_BUDGET_BYTES,
        per_user_storage_cap_bytes=per_user_cap,
        daily_image_used=daily_image_used,
        daily_image_limit=daily_image_limit,
        daily_video_used=daily_video_used,
        daily_video_limit=daily_video_limit,
        daily_cf_neurons_used=daily_cf_neurons_used,
        daily_cf_neuron_limit=daily_cf_neuron_limit,
        daily_hf_gpu_seconds_used=daily_hf_gpu_seconds_used,
        daily_hf_gpu_seconds_limit=daily_hf_gpu_seconds_limit,
        video_worker_busy=video_worker_busy,
        providers=providers,
    )


def list_admin_users(
    db: Session,
    *,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> AdminUserListResponse:
    """List users with roles, credit balances, storage usage, and real job counts."""
    filters = []
    cleaned_q = (q or "").strip()
    if cleaned_q:
        pattern = f"%{cleaned_q}%"
        filters.append(
            or_(
                Profile.email.ilike(pattern),
                Profile.full_name.ilike(pattern),
            )
        )

    total = int(db.scalar(select(func.count(Profile.id)).where(*filters)) or 0)
    profiles = list(
        db.scalars(
            select(Profile)
            .where(*filters)
            .order_by(Profile.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    )
    if not profiles:
        return AdminUserListResponse(items=[], total=total, limit=limit, offset=offset)

    user_ids = [p.id for p in profiles]

    role_rows = db.execute(
        select(UserRole.user_id, UserRole.role).where(UserRole.user_id.in_(user_ids))
    ).all()
    roles_by_user: dict[uuid.UUID, list[str]] = {}
    for uid, role in role_rows:
        roles_by_user.setdefault(uid, []).append(role)

    wallets = list(
        db.scalars(select(CreditWallet).where(CreditWallet.user_id.in_(user_ids)))
    )
    wallets_by_user: dict[uuid.UUID, dict[str, CreditWallet]] = {}
    for w in wallets:
        wallets_by_user.setdefault(w.user_id, {})[w.wallet_type] = w

    job_count_rows = db.execute(
        select(GenerationJob.user_id, func.count(GenerationJob.id))
        .where(GenerationJob.user_id.in_(user_ids))
        .group_by(GenerationJob.user_id)
    ).all()
    jobs_by_user = {uid: int(cnt) for uid, cnt in job_count_rows}

    items: list[AdminUserRowOut] = []
    for p in profiles:
        uw = wallets_by_user.get(p.id, {})
        vid_w = uw.get("video")
        img_w = uw.get("image")
        user_roles = sorted(roles_by_user.get(p.id, ["user"]))
        items.append(
            AdminUserRowOut(
                id=p.id,
                email=p.email,
                full_name=p.full_name,
                avatar_url=p.avatar_url,
                auth_provider=p.auth_provider,
                roles=user_roles,
                video_balance=int(vid_w.balance) if vid_w else 0,
                video_daily_allowance=int(vid_w.daily_allowance) if vid_w else 20,
                image_balance=int(img_w.balance) if img_w else 0,
                image_daily_allowance=int(img_w.daily_allowance) if img_w else 20,
                storage_used_bytes=int(p.storage_used_bytes or 0),
                total_jobs=jobs_by_user.get(p.id, 0),
                last_login_at=p.last_login_at,
                created_at=p.created_at,
            )
        )

    return AdminUserListResponse(items=items, total=total, limit=limit, offset=offset)


def list_admin_jobs(
    db: Session,
    *,
    status_filter: str = "all",
    media_type: str = "all",
    limit: int = 50,
    offset: int = 0,
) -> AdminJobListResponse:
    """List generation jobs across all users with optional status & media type filters."""
    filters = []
    if status_filter == "active":
        filters.append(GenerationJob.status.in_(IN_FLIGHT_STATUSES))
    elif status_filter and status_filter != "all":
        filters.append(GenerationJob.status == status_filter)

    if media_type == "image":
        filters.append(GenerationJob.job_type.in_(IMAGE_JOB_TYPES))
    elif media_type == "video":
        filters.append(GenerationJob.job_type.in_(VIDEO_JOB_TYPES))

    total = int(db.scalar(select(func.count(GenerationJob.id)).where(*filters)) or 0)
    rows = db.execute(
        select(GenerationJob, Profile.email, Profile.full_name)
        .join(Profile, GenerationJob.user_id == Profile.id)
        .where(*filters)
        .order_by(GenerationJob.created_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    items: list[AdminJobRowOut] = []
    for job, email, full_name in rows:
        items.append(
            AdminJobRowOut(
                id=job.id,
                user_id=job.user_id,
                user_email=email,
                user_full_name=full_name,
                job_type=job.job_type,
                status=job.status,
                original_prompt=job.original_prompt,
                normalized_prompt=job.normalized_prompt,
                detected_language=job.detected_language,
                provider_name=job.provider_name,
                model_name=job.model_name,
                credit_cost=job.credit_cost,
                refunded=job.refunded,
                error_message=job.error_message,
                duration_ms=job.duration_ms,
                created_at=job.created_at,
                completed_at=job.completed_at,
            )
        )

    return AdminJobListResponse(items=items, total=total, limit=limit, offset=offset)


def adjust_user_credits(
    db: Session,
    *,
    admin_user: AuthenticatedUser,
    target_user_id: uuid.UUID,
    payload: AdminCreditAdjustRequest,
) -> AdminCreditAdjustResponse:
    """Atomically adjust a user's wallet and write an `admin_adjustment` ledger row."""
    now = datetime.now(timezone.utc)
    with _dialect_write_guard(db):
        wallet = db.scalar(
            select(CreditWallet)
            .where(
                CreditWallet.user_id == target_user_id,
                CreditWallet.wallet_type == payload.wallet_type,
            )
            .with_for_update()
        )
        if wallet is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Target user wallet not found.",
            )

        new_balance = int(wallet.balance) + payload.amount_delta
        if new_balance < 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Credit adjustment cannot reduce wallet balance below zero.",
            )

        wallet.balance = new_balance
        wallet.updated_at = now

        entry = CreditLedger(
            user_id=target_user_id,
            wallet_id=wallet.id,
            wallet_type=payload.wallet_type,
            entry_type="admin_adjustment",
            amount_delta=payload.amount_delta,
            balance_after=new_balance,
            job_id=None,
            idempotency_key=f"admin_adj:{uuid.uuid4()}",
            description=f"Admin adjustment ({payload.amount_delta:+d}): {payload.reason}",
            metadata_json={
                "adjusted_by_admin_id": str(admin_user.user_id),
                "adjusted_by_email": admin_user.email,
                "reason": payload.reason,
            },
            created_at=now,
        )
        db.add(entry)
        db.commit()
        db.refresh(entry)

    return AdminCreditAdjustResponse(
        user_id=target_user_id,
        wallet_type=payload.wallet_type,
        amount_delta=payload.amount_delta,
        balance_after=new_balance,
        ledger_entry=CreditLedgerEntryOut.model_validate(entry),
    )


def get_admin_settings(db: Session) -> AdminSettingsResponse:
    """Return all pricing rows (active + inactive) and system limits."""
    ensure_missing_default_pricing(db)
    rows = list(
        db.scalars(
            select(PricingSetting).order_by(
                PricingSetting.media_type.asc(), PricingSetting.credit_cost.asc()
            )
        )
    )
    cf_neurons_used, _ = get_cf_neuron_usage(db)
    hf_gpu_seconds_used, _ = get_hf_gpu_seconds_usage(db)
    limits = AdminSystemLimitsOut(
        daily_image_generation_limit=_get_daily_limit(db, "image"),
        daily_video_generation_limit=_get_daily_limit(db, "video"),
        daily_cf_neuron_limit=get_cf_neuron_limit(db),
        daily_cf_neurons_used=cf_neurons_used,
        daily_hf_gpu_seconds_limit=get_hf_gpu_seconds_limit(db),
        daily_hf_gpu_seconds_used=hf_gpu_seconds_used,
        per_user_storage_cap_bytes=get_per_user_storage_cap_bytes(db),
    )
    return AdminSettingsResponse(
        pricing=[PricingItemOut.model_validate(row) for row in rows],
        limits=limits,
    )


def update_admin_pricing(
    db: Session,
    *,
    setting_key: str,
    payload: AdminPricingUpdateRequest,
) -> AdminSettingsResponse:
    """Update credit cost or active state for an existing pricing option."""
    pricing = db.scalar(
        select(PricingSetting)
        .where(PricingSetting.setting_key == setting_key)
        .with_for_update()
    )
    if pricing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Pricing key '{setting_key}' not found.",
        )

    changed = False
    if "credit_cost" in payload.model_fields_set and payload.credit_cost is not None:
        pricing.credit_cost = payload.credit_cost
        changed = True
    if "is_active" in payload.model_fields_set and payload.is_active is not None:
        pricing.is_active = payload.is_active
        changed = True

    if changed:
        pricing.updated_at = datetime.now(timezone.utc)
        db.commit()

    return get_admin_settings(db)


def _upsert_system_setting(
    db: Session,
    *,
    setting_key: str,
    value_json: dict,
    description: str,
    now: datetime,
) -> None:
    existing = db.scalar(
        select(SystemSetting)
        .where(SystemSetting.setting_key == setting_key)
        .with_for_update()
    )
    if existing is None:
        db.add(
            SystemSetting(
                setting_key=setting_key,
                value_json=value_json,
                description=description,
                created_at=now,
                updated_at=now,
            )
        )
    else:
        existing.value_json = value_json
        existing.updated_at = now


def update_admin_limits(
    db: Session,
    *,
    payload: AdminLimitsUpdateRequest,
) -> AdminSettingsResponse:
    """Update app-wide daily image/video generation limits and per-user storage cap."""
    now = datetime.now(timezone.utc)
    changed = False

    if (
        "daily_image_generation_limit" in payload.model_fields_set
        and payload.daily_image_generation_limit is not None
    ):
        _upsert_system_setting(
            db,
            setting_key="daily_image_generation_limit",
            value_json={"limit": payload.daily_image_generation_limit},
            description="App-wide daily image generation limit",
            now=now,
        )
        changed = True

    if (
        "daily_video_generation_limit" in payload.model_fields_set
        and payload.daily_video_generation_limit is not None
    ):
        _upsert_system_setting(
            db,
            setting_key="daily_video_generation_limit",
            value_json={"limit": payload.daily_video_generation_limit},
            description="App-wide daily video generation limit",
            now=now,
        )
        changed = True

    if (
        "daily_cf_neuron_limit" in payload.model_fields_set
        and payload.daily_cf_neuron_limit is not None
    ):
        _upsert_system_setting(
            db,
            setting_key="daily_cf_neuron_limit",
            value_json={"limit": payload.daily_cf_neuron_limit},
            description="App-wide daily Cloudflare Workers AI neuron cap (free tier 10,000/day)",
            now=now,
        )
        changed = True

    if (
        "daily_hf_gpu_seconds_limit" in payload.model_fields_set
        and payload.daily_hf_gpu_seconds_limit is not None
    ):
        _upsert_system_setting(
            db,
            setting_key="daily_hf_gpu_seconds_limit",
            value_json={"limit": payload.daily_hf_gpu_seconds_limit},
            description="App-wide daily Hugging Face ZeroGPU GPU seconds cap",
            now=now,
        )
        changed = True

    if (
        "per_user_storage_cap_bytes" in payload.model_fields_set
        and payload.per_user_storage_cap_bytes is not None
    ):
        _upsert_system_setting(
            db,
            setting_key="per_user_storage_cap_bytes",
            value_json={"limit_bytes": payload.per_user_storage_cap_bytes},
            description="Per-user private media storage cap in bytes",
            now=now,
        )
        changed = True

    if changed:
        db.commit()

    return get_admin_settings(db)


def admin_refund_job(
    db: Session,
    *,
    job_id: uuid.UUID,
) -> AdminJobRefundResponse:
    """Allow an admin to mark a stuck/failed unrefunded job failed and refund once."""
    job = db.scalar(select(GenerationJob).where(GenerationJob.id == job_id))
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Generation job not found.",
        )
    if job.status == "completed":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Completed jobs cannot be manually refunded.",
        )

    updated_job, balance_after, refund_applied = refund_failed_job(
        db,
        job_id=job_id,
        error_message=job.error_message or "Marked failed and refunded by admin",
        target_status="failed",
    )
    return AdminJobRefundResponse(
        job_id=updated_job.id,
        status=updated_job.status,
        refund_applied=refund_applied,
        user_balance_after=balance_after,
    )
