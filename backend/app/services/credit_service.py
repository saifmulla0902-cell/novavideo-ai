from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import threading
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import CreditLedger, CreditWallet, GenerationJob, PricingSetting, SystemSetting
from app.providers.huggingface import estimate_ltx_gpu_seconds
from app.services.byok_service import has_user_hf_token
from app.schemas.auth import WalletOut
from app.schemas.credits import (
    AppDailyUsageOut,
    CreditHistoryResponse,
    CreditLedgerEntryOut,
    CreditsBalanceResponse,
    PricingItemOut,
    PricingListResponse,
    QuoteRequest,
    QuoteResponse,
)

DAILY_VIDEO_CREDITS = 20
DAILY_IMAGE_CREDITS = 20
RESET_INTERVAL = timedelta(hours=24)

IMAGE_JOB_TYPES = ("text_to_image", "image_to_image")
VIDEO_JOB_TYPES = ("text_to_video", "image_to_video")
QUOTA_COUNTED_STATUSES = (
    "preparing_prompt",
    "waiting_in_queue",
    "generating",
    "saving",
    "completed",
)

QUOTA_EXCEEDED_MESSAGE = "Today's free GPU quota is finished. Please try again later."
INSUFFICIENT_CREDITS_MESSAGE = "Insufficient credits"

DEFAULT_PRICING_SEED: list[dict] = [
    {
        "id": uuid.UUID("11111111-1111-4111-8111-111111111101"),
        "setting_key": "video_4s_480p",
        "media_type": "video",
        "credit_cost": 10,
        "spec_json": {"duration_seconds": 4, "resolution": "480p"},
    },
    {
        "id": uuid.UUID("11111111-1111-4111-8111-111111111102"),
        "setting_key": "video_4s_720p",
        "media_type": "video",
        "credit_cost": 20,
        "spec_json": {"duration_seconds": 4, "resolution": "720p"},
    },
    {
        "id": uuid.UUID("11111111-1111-4111-8111-111111111103"),
        "setting_key": "video_6s_480p",
        "media_type": "video",
        "credit_cost": 15,
        "spec_json": {"duration_seconds": 6, "resolution": "480p"},
    },
    {
        "id": uuid.UUID("11111111-1111-4111-8111-111111111104"),
        "setting_key": "video_6s_720p",
        "media_type": "video",
        "credit_cost": 30,
        "spec_json": {"duration_seconds": 6, "resolution": "720p"},
    },
    {
        "id": uuid.UUID("11111111-1111-4111-8111-111111111105"),
        "setting_key": "video_8s_480p",
        "media_type": "video",
        "credit_cost": 20,
        "spec_json": {"duration_seconds": 8, "resolution": "480p"},
    },
    {
        "id": uuid.UUID("11111111-1111-4111-8111-111111111106"),
        "setting_key": "video_8s_720p",
        "media_type": "video",
        "credit_cost": 40,
        "spec_json": {"duration_seconds": 8, "resolution": "720p"},
    },
    {
        "id": uuid.UUID("11111111-1111-4111-8111-111111111107"),
        "setting_key": "image_standard",
        "media_type": "image",
        "credit_cost": 5,
        "spec_json": {"quality": "standard"},
    },
    {
        "id": uuid.UUID("11111111-1111-4111-8111-111111111108"),
        "setting_key": "image_high_quality",
        "media_type": "image",
        "credit_cost": 10,
        "spec_json": {"quality": "high_quality"},
    },
    {
        "id": uuid.UUID("11111111-1111-4111-8111-111111111109"),
        "setting_key": "image_standard_editing",
        "media_type": "image",
        "credit_cost": 5,
        "spec_json": {"quality": "standard_editing"},
    },
    {
        "id": uuid.UUID("11111111-1111-4111-8111-111111111110"),
        "setting_key": "video_4s_512p_audio",
        "media_type": "video",
        "credit_cost": 15,
        "spec_json": {
            "duration_seconds": 4,
            "resolution": "512p",
            "engine": "ltx",
            "audio": True,
        },
    },
    {
        "id": uuid.UUID("11111111-1111-4111-8111-111111111111"),
        "setting_key": "video_4s_720p_audio",
        "media_type": "video",
        "credit_cost": 20,
        "spec_json": {
            "duration_seconds": 4,
            "resolution": "720p",
            "engine": "ltx",
            "audio": True,
        },
    },
    {
        "id": uuid.UUID("11111111-1111-4111-8111-111111111112"),
        "setting_key": "video_4s_1024p_upscaled_audio",
        "media_type": "video",
        "credit_cost": 20,
        "spec_json": {
            "duration_seconds": 4,
            "resolution": "1024p_upscaled",
            "engine": "ltx",
            "audio": True,
        },
    },
    {
        "id": uuid.UUID("11111111-1111-4111-8111-111111111113"),
        "setting_key": "video_3s_480p",
        "media_type": "video",
        "credit_cost": 8,
        "spec_json": {"duration_seconds": 3, "resolution": "480p"},
    },
    {
        "id": uuid.UUID("11111111-1111-4111-8111-111111111114"),
        "setting_key": "video_2s_512p_audio",
        "media_type": "video",
        "credit_cost": 8,
        "spec_json": {
            "duration_seconds": 2,
            "resolution": "512p",
            "engine": "ltx",
            "audio": True,
        },
    },
    {
        "id": uuid.UUID("11111111-1111-4111-8111-111111111115"),
        "setting_key": "video_2s_720p_audio",
        "media_type": "video",
        "credit_cost": 12,
        "spec_json": {
            "duration_seconds": 2,
            "resolution": "720p",
            "engine": "ltx",
            "audio": True,
        },
    },
    {
        "id": uuid.UUID("11111111-1111-4111-8111-111111111116"),
        "setting_key": "video_2s_1024p_upscaled_audio",
        "media_type": "video",
        "credit_cost": 14,
        "spec_json": {
            "duration_seconds": 2,
            "resolution": "1024p_upscaled",
            "engine": "ltx",
            "audio": True,
        },
    },
    {
        "id": uuid.UUID("11111111-1111-4111-8111-111111111117"),
        "setting_key": "video_3s_512p_audio",
        "media_type": "video",
        "credit_cost": 12,
        "spec_json": {
            "duration_seconds": 3,
            "resolution": "512p",
            "engine": "ltx",
            "audio": True,
        },
    },
    {
        "id": uuid.UUID("11111111-1111-4111-8111-111111111118"),
        "setting_key": "video_3s_720p_audio",
        "media_type": "video",
        "credit_cost": 16,
        "spec_json": {
            "duration_seconds": 3,
            "resolution": "720p",
            "engine": "ltx",
            "audio": True,
        },
    },
    {
        "id": uuid.UUID("11111111-1111-4111-8111-111111111119"),
        "setting_key": "video_3s_1024p_upscaled_audio",
        "media_type": "video",
        "credit_cost": 18,
        "spec_json": {
            "duration_seconds": 3,
            "resolution": "1024p_upscaled",
            "engine": "ltx",
            "audio": True,
        },
    },
]

DEFAULT_PRICING_BY_KEY: dict[str, dict] = {
    item["setting_key"]: item for item in DEFAULT_PRICING_SEED
}

DEFAULT_SYSTEM_LIMITS: dict[str, int] = {
    "daily_image_generation_limit": 100,
    "daily_video_generation_limit": 15,
    "daily_cf_neuron_limit": 9500,
    "daily_hf_gpu_seconds_limit": 300,
}

# Verified Cloudflare Workers AI free-tier neuron rates (shared 10,000 neurons/day @ 00:00 UTC)
DEFAULT_DAILY_CF_NEURON_LIMIT = 9500
CF_NEURON_COSTS: dict[str, int] = {
    "translation": 8,
    "prompt_enhance": 10,
    "text_safety": 10,
    "image_safety": 16,
    "text_to_image_standard": 58,
    "text_to_image_high_quality": 96,
    "text_to_image_klein": 105,
    "image_to_image_edit": 126,
    "image_to_image_edit_square": 131,
}

# Verified Hugging Face ZeroGPU estimates shared across Wan 2.2 + LTX-2.3 (actual GPUs logged per run)
DEFAULT_DAILY_HF_GPU_SECONDS_LIMIT = 300
HF_GPU_SECONDS_ESTIMATE: dict[str, int] = {
    "text_to_video": 40,
    "image_to_video": 60,
    "text_to_video_chained": 100,
    "image_to_video_chained": 120,
    "ltx_512p": 45,
    "ltx_720p": 60,
    "ltx_1024p_upscaled": 75,
}

# Used only on SQLite (which lacks row-level SELECT FOR UPDATE across connections in tests)
_SQLITE_WRITE_LOCK = threading.RLock()


@contextmanager
def _dialect_write_guard(db: Session):
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "sqlite":
        with _SQLITE_WRITE_LOCK:
            yield
    else:
        yield


def _to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def seed_default_settings(db: Session) -> None:
    """Ensure canonical pricing_settings and system_settings rows exist (for isolated tests)."""
    for item in DEFAULT_PRICING_SEED:
        existing = db.scalar(
            select(PricingSetting).where(PricingSetting.setting_key == item["setting_key"])
        )
        if existing is None:
            db.add(
                PricingSetting(
                    id=item["id"],
                    setting_key=item["setting_key"],
                    media_type=item["media_type"],
                    credit_cost=item["credit_cost"],
                    spec_json=item["spec_json"],
                    is_active=True,
                )
            )

    for key, limit in DEFAULT_SYSTEM_LIMITS.items():
        existing_sys = db.scalar(
            select(SystemSetting).where(SystemSetting.setting_key == key)
        )
        if existing_sys is None:
            db.add(
                SystemSetting(
                    setting_key=key,
                    value_json={"limit": limit},
                    description=f"Default app-wide limit for {key}",
                )
            )
    db.commit()


def apply_due_reset_to_wallet(db: Session, wallet: CreditWallet, now: datetime) -> bool:
    """
    If `now >= wallet.next_reset_at`, advance the individual 24-hour cycle anchored
    to the user's signup time, reset wallet.balance to daily_allowance, and write
    a `daily_reset` ledger entry. Returns True if a reset occurred.
    """
    current_next_reset = _to_utc(wallet.next_reset_at)
    if now < current_next_reset:
        return False

    cycle_start = _to_utc(wallet.cycle_started_at)
    next_reset = current_next_reset
    while next_reset <= now:
        cycle_start = next_reset
        next_reset = cycle_start + RESET_INTERVAL

    old_balance = wallet.balance
    new_balance = wallet.daily_allowance
    delta = new_balance - old_balance

    wallet.balance = new_balance
    wallet.cycle_started_at = cycle_start
    wallet.next_reset_at = next_reset
    wallet.updated_at = now

    db.add(
        CreditLedger(
            user_id=wallet.user_id,
            wallet_id=wallet.id,
            wallet_type=wallet.wallet_type,
            entry_type="daily_reset",
            amount_delta=delta,
            balance_after=new_balance,
            idempotency_key=f"daily_reset:{wallet.id}:{cycle_start.isoformat()}",
            description=f"Individual 24-hour reset to {new_balance} {wallet.wallet_type} credits",
            metadata_json={"previous_balance": old_balance},
            created_at=now,
        )
    )
    return True


def _utc_day_key(now: datetime) -> str:
    return _to_utc(now).strftime("%Y-%m-%d")


def _get_numeric_system_limit(
    db: Session,
    *,
    setting_key: str,
    default_limit: int,
    lock: bool = False,
) -> int:
    stmt = select(SystemSetting).where(SystemSetting.setting_key == setting_key)
    if lock:
        stmt = stmt.with_for_update()
    row = db.scalar(stmt)
    if row is None or not isinstance(row.value_json, dict) or "limit" not in row.value_json:
        return default_limit
    return max(0, int(row.value_json["limit"]))


def _get_daily_counter_usage(
    db: Session,
    *,
    setting_key: str,
    value_field: str,
    now: datetime | None = None,
    lock: bool = False,
) -> tuple[int, dict[str, int]]:
    current_time = _to_utc(now) if now else datetime.now(timezone.utc)
    today_key = _utc_day_key(current_time)
    stmt = select(SystemSetting).where(SystemSetting.setting_key == setting_key)
    if lock:
        stmt = stmt.with_for_update()
    row = db.scalar(stmt)
    if row is None or not isinstance(row.value_json, dict):
        return 0, {}
    if row.value_json.get("date") != today_key:
        return 0, {}
    used = max(0, int(row.value_json.get(value_field, 0)))
    raw_breakdown = row.value_json.get("breakdown")
    breakdown = (
        {str(k): int(v) for k, v in raw_breakdown.items()}
        if isinstance(raw_breakdown, dict)
        else {}
    )
    return used, breakdown


def _add_daily_counter_in_tx(
    db: Session,
    *,
    setting_key: str,
    value_field: str,
    description: str,
    category: str,
    amount: int,
    now: datetime,
) -> int:
    if amount <= 0:
        used, _ = _get_daily_counter_usage(
            db, setting_key=setting_key, value_field=value_field, now=now
        )
        return used
    today_key = _utc_day_key(now)
    row = db.scalar(
        select(SystemSetting)
        .where(SystemSetting.setting_key == setting_key)
        .with_for_update()
    )
    if row is None:
        new_used = int(amount)
        db.add(
            SystemSetting(
                setting_key=setting_key,
                value_json={
                    "date": today_key,
                    value_field: new_used,
                    "breakdown": {category: int(amount)},
                },
                description=description,
                created_at=now,
                updated_at=now,
            )
        )
        return new_used

    payload = row.value_json if isinstance(row.value_json, dict) else {}
    if payload.get("date") != today_key:
        current_used = 0
        breakdown: dict[str, int] = {}
    else:
        current_used = max(0, int(payload.get(value_field, 0)))
        raw_bd = payload.get("breakdown")
        breakdown = {str(k): int(v) for k, v in raw_bd.items()} if isinstance(raw_bd, dict) else {}

    new_used = current_used + int(amount)
    breakdown[category] = int(breakdown.get(category, 0)) + int(amount)
    row.value_json = {
        "date": today_key,
        value_field: new_used,
        "breakdown": breakdown,
    }
    row.updated_at = now
    return new_used


def get_cf_neuron_limit(db: Session, lock: bool = False) -> int:
    return _get_numeric_system_limit(
        db,
        setting_key="daily_cf_neuron_limit",
        default_limit=DEFAULT_DAILY_CF_NEURON_LIMIT,
        lock=lock,
    )


def get_cf_neuron_usage(
    db: Session,
    now: datetime | None = None,
    lock: bool = False,
) -> tuple[int, dict[str, int]]:
    return _get_daily_counter_usage(
        db,
        setting_key="daily_cf_neurons_usage",
        value_field="neurons_used",
        now=now,
        lock=lock,
    )


def record_cf_neuron_usage(
    db: Session,
    *,
    category: str,
    neurons: int,
    now: datetime | None = None,
) -> int:
    """Persistently count Cloudflare neurons spent (even when safety blocks a request)."""
    current_time = _to_utc(now) if now else datetime.now(timezone.utc)
    with _dialect_write_guard(db):
        updated = _add_daily_counter_in_tx(
            db,
            setting_key="daily_cf_neurons_usage",
            value_field="neurons_used",
            description="Daily Cloudflare Workers AI neuron counter (including safety & translation)",
            category=category,
            amount=neurons,
            now=current_time,
        )
        db.commit()
        return updated


def check_cf_neuron_quota(
    db: Session,
    *,
    additional_neurons: int = 0,
    now: datetime | None = None,
) -> tuple[int, int]:
    """Ensure today's Cloudflare Workers AI neuron budget is not exceeded."""
    current_time = _to_utc(now) if now else datetime.now(timezone.utc)
    used, _ = get_cf_neuron_usage(db, now=current_time)
    limit = get_cf_neuron_limit(db)
    if used + max(0, additional_neurons) > limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=QUOTA_EXCEEDED_MESSAGE,
        )
    return used, limit


def get_hf_gpu_seconds_limit(db: Session, lock: bool = False) -> int:
    return _get_numeric_system_limit(
        db,
        setting_key="daily_hf_gpu_seconds_limit",
        default_limit=DEFAULT_DAILY_HF_GPU_SECONDS_LIMIT,
        lock=lock,
    )


def get_hf_gpu_seconds_usage(
    db: Session,
    now: datetime | None = None,
    lock: bool = False,
) -> tuple[int, dict[str, int]]:
    return _get_daily_counter_usage(
        db,
        setting_key="daily_hf_gpu_seconds_usage",
        value_field="gpu_seconds_used",
        now=now,
        lock=lock,
    )


def record_hf_gpu_seconds_usage(
    db: Session,
    *,
    category: str,
    gpu_seconds: int,
    now: datetime | None = None,
) -> int:
    """Persistently record actual Hugging Face ZeroGPU seconds consumed today (UTC)."""
    current_time = _to_utc(now) if now else datetime.now(timezone.utc)
    with _dialect_write_guard(db):
        updated = _add_daily_counter_in_tx(
            db,
            setting_key="daily_hf_gpu_seconds_usage",
            value_field="gpu_seconds_used",
            description="Daily Hugging Face ZeroGPU actual seconds counter",
            category=category,
            amount=gpu_seconds,
            now=current_time,
        )
        db.commit()
        return updated


def _count_in_flight_hf_gpu_seconds(db: Session, now: datetime) -> int:
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    in_flight = list(
        db.scalars(
            select(GenerationJob).where(
                GenerationJob.job_type.in_(VIDEO_JOB_TYPES),
                GenerationJob.uses_personal_hf_token.is_(False),
                GenerationJob.status.in_(
                    ("preparing_prompt", "waiting_in_queue", "generating", "saving")
                ),
                GenerationJob.created_at >= day_start,
            )
        )
    )
    total = 0
    for j in in_flight:
        est = (
            int(j.settings_json.get("estimated_gpu_seconds"))
            if isinstance(j.settings_json, dict)
            and j.settings_json.get("estimated_gpu_seconds") is not None
            else HF_GPU_SECONDS_ESTIMATE.get(j.job_type, 40)
        )
        total += max(0, est)
    return total


def _hf_gpu_seconds_for_quote(
    req: QuoteRequest,
    *,
    job_type_override: str | None = None,
) -> tuple[str, int]:
    if req.media_type != "video":
        return "none", 0
    resolved_type = job_type_override or req.job_type or "text_to_video"
    if req.engine == "ltx":
        res_key = "512p" if req.resolution in ("480p", "512p") else (req.resolution or "720p")
        dur = int(req.duration_seconds or 4)
        return resolved_type, estimate_ltx_gpu_seconds(dur, res_key, req.aspect_ratio)
    if req.duration_seconds in (6, 8):
        base = HF_GPU_SECONDS_ESTIMATE.get(f"{resolved_type}_chained", 100)
    elif req.duration_seconds == 3:
        base = 50 if resolved_type == "image_to_video" else 31
    else:
        base = HF_GPU_SECONDS_ESTIMATE.get(resolved_type, 40)
    steps = max(4, min(8, int(req.steps or 4)))
    return resolved_type, max(base, round(base * (steps / 4.0)))


def _cf_neurons_for_quote(req: QuoteRequest) -> tuple[str, int]:
    if req.media_type != "image":
        return "none", 0
    if req.quality == "standard_editing":
        if req.aspect_ratio == "1:1":
            return (
                "image_to_image_edit_square",
                CF_NEURON_COSTS["image_to_image_edit_square"],
            )
        return "image_to_image_edit", CF_NEURON_COSTS["image_to_image_edit"]
    if req.quality == "high_quality":
        return "text_to_image_high_quality", CF_NEURON_COSTS["text_to_image_high_quality"]
    if req.aspect_ratio and req.aspect_ratio != "1:1":
        return "text_to_image_klein", CF_NEURON_COSTS["text_to_image_klein"]
    return "text_to_image_standard", CF_NEURON_COSTS["text_to_image_standard"]


def _get_daily_limit(db: Session, media_type: str, lock: bool = False) -> int:
    setting_key = (
        "daily_image_generation_limit"
        if media_type == "image"
        else "daily_video_generation_limit"
    )
    stmt = select(SystemSetting).where(SystemSetting.setting_key == setting_key)
    if lock:
        stmt = stmt.with_for_update()
    row = db.scalar(stmt)
    if row is None or not isinstance(row.value_json, dict) or "limit" not in row.value_json:
        return DEFAULT_SYSTEM_LIMITS[setting_key]
    return int(row.value_json["limit"])


def _count_daily_generations(db: Session, media_type: str, now: datetime) -> int:
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    job_types = IMAGE_JOB_TYPES if media_type == "image" else VIDEO_JOB_TYPES
    filters = [
        GenerationJob.job_type.in_(job_types),
        GenerationJob.status.in_(QUOTA_COUNTED_STATUSES),
        GenerationJob.created_at >= day_start,
    ]
    if media_type == "video":
        filters.append(GenerationJob.uses_personal_hf_token.is_(False))
    count = db.scalar(select(func.count(GenerationJob.id)).where(*filters))
    return int(count or 0)


def _resolve_pricing_key(req: QuoteRequest) -> str:
    if req.media_type == "image":
        if req.quality is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="quality is required for image quotes (standard, high_quality, or standard_editing).",
            )
        return f"image_{req.quality}"

    if req.duration_seconds is None or req.resolution is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="duration_seconds and resolution are required for video quotes.",
        )
    if req.engine == "ltx":
        if req.duration_seconds not in (2, 3, 4):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="LTX-2.3 with native audio supports 2s, 3s, and 4s videos only.",
            )
        if req.resolution in ("480p", "512p"):
            return f"video_{req.duration_seconds}s_512p_audio"
        if req.resolution == "720p":
            return f"video_{req.duration_seconds}s_720p_audio"
        if req.resolution == "1024p_upscaled":
            if req.aspect_ratio and req.aspect_ratio not in ("1:1", "3:2", "2:3"):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="1024p (Upscaled) is only available for 1:1, 3:2, and 2:3 aspect ratios.",
                )
            return f"video_{req.duration_seconds}s_1024p_upscaled_audio"
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="LTX-2.3 supports 512p, 720p, and 1024p_upscaled resolutions only.",
        )
    if req.duration_seconds not in (3, 4, 6, 8):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Wan 2.2 supports 3s, 4s, 6s, and 8s durations only.",
        )
    return f"video_{req.duration_seconds}s_{req.resolution}"


def ensure_missing_default_pricing(db: Session) -> None:
    """Idempotently insert any new default pricing rows missing in an existing database."""
    existing_keys = set(db.scalars(select(PricingSetting.setting_key)))
    missing = [
        item for item in DEFAULT_PRICING_SEED if item["setting_key"] not in existing_keys
    ]
    if not missing:
        return
    with _dialect_write_guard(db):
        existing_keys = set(db.scalars(select(PricingSetting.setting_key)))
        added = False
        for item in missing:
            if item["setting_key"] not in existing_keys:
                db.add(
                    PricingSetting(
                        id=item["id"],
                        setting_key=item["setting_key"],
                        media_type=item["media_type"],
                        credit_cost=item["credit_cost"],
                        spec_json=item["spec_json"],
                        is_active=True,
                    )
                )
                added = True
        if added:
            try:
                db.commit()
            except IntegrityError:
                db.rollback()


def _get_active_pricing_row(db: Session, setting_key: str) -> PricingSetting:
    pricing = db.scalar(
        select(PricingSetting).where(PricingSetting.setting_key == setting_key)
    )
    if pricing is None and setting_key in DEFAULT_PRICING_BY_KEY:
        item = DEFAULT_PRICING_BY_KEY[setting_key]
        with _dialect_write_guard(db):
            pricing = db.scalar(
                select(PricingSetting).where(PricingSetting.setting_key == setting_key)
            )
            if pricing is None:
                db.add(
                    PricingSetting(
                        id=item["id"],
                        setting_key=item["setting_key"],
                        media_type=item["media_type"],
                        credit_cost=item["credit_cost"],
                        spec_json=item["spec_json"],
                        is_active=True,
                    )
                )
                try:
                    db.commit()
                except IntegrityError:
                    db.rollback()
                pricing = db.scalar(
                    select(PricingSetting).where(PricingSetting.setting_key == setting_key)
                )
    if pricing is None or not pricing.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Pricing option '{setting_key}' is not active or supported.",
        )
    return pricing


def _load_locked_wallets(
    db: Session, user_id: uuid.UUID, lock: bool = False
) -> dict[str, CreditWallet]:
    stmt = select(CreditWallet).where(CreditWallet.user_id == user_id)
    if lock:
        stmt = stmt.with_for_update()
    wallets = list(db.scalars(stmt))
    by_type = {w.wallet_type: w for w in wallets}
    if "video" not in by_type or "image" not in by_type:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credit wallets not initialized. Call POST /api/v1/auth/sync first.",
        )
    return by_type


def get_credit_balances(
    db: Session, user_id: uuid.UUID, now: datetime | None = None
) -> CreditsBalanceResponse:
    """Return user's video and image wallets (applying any due 24h reset) plus app-wide daily usage."""
    current_time = _to_utc(now) if now else datetime.now(timezone.utc)

    with _dialect_write_guard(db):
        wallets = _load_locked_wallets(db, user_id, lock=True)
        changed = False
        for wallet in (wallets["video"], wallets["image"]):
            if apply_due_reset_to_wallet(db, wallet, current_time):
                changed = True
        if changed:
            db.commit()
            db.refresh(wallets["video"])
            db.refresh(wallets["image"])

    image_limit = _get_daily_limit(db, "image")
    video_limit = _get_daily_limit(db, "video")
    image_used = _count_daily_generations(db, "image", current_time)
    video_used = _count_daily_generations(db, "video", current_time)
    cf_used, _ = get_cf_neuron_usage(db, now=current_time)
    cf_limit = get_cf_neuron_limit(db)
    hf_used, _ = get_hf_gpu_seconds_usage(db, now=current_time)
    hf_limit = get_hf_gpu_seconds_limit(db)

    return CreditsBalanceResponse(
        video=WalletOut.model_validate(wallets["video"]),
        image=WalletOut.model_validate(wallets["image"]),
        app_daily_usage=AppDailyUsageOut(
            image_used=image_used,
            image_limit=image_limit,
            video_used=video_used,
            video_limit=video_limit,
            cf_neurons_used=cf_used,
            cf_neurons_limit=cf_limit,
            hf_gpu_seconds_used=hf_used,
            hf_gpu_seconds_limit=hf_limit,
        ),
    )


def get_credit_history(
    db: Session,
    user_id: uuid.UUID,
    wallet_type: str | None = None,
    entry_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> CreditHistoryResponse:
    """Return paginated credit_ledger entries strictly for the authenticated user."""
    filters = [CreditLedger.user_id == user_id]
    if wallet_type:
        filters.append(CreditLedger.wallet_type == wallet_type)
    if entry_type:
        filters.append(CreditLedger.entry_type == entry_type)

    total = int(
        db.scalar(select(func.count(CreditLedger.id)).where(*filters)) or 0
    )
    rows = list(
        db.scalars(
            select(CreditLedger)
            .where(*filters)
            .order_by(CreditLedger.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    )

    return CreditHistoryResponse(
        items=[CreditLedgerEntryOut.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


def get_pricing_catalog(db: Session) -> PricingListResponse:
    """Return active backend-authoritative pricing settings."""
    ensure_missing_default_pricing(db)
    rows = list(
        db.scalars(
            select(PricingSetting)
            .where(PricingSetting.is_active.is_(True))
            .order_by(PricingSetting.media_type, PricingSetting.credit_cost)
        )
    )
    video_items = [PricingItemOut.model_validate(r) for r in rows if r.media_type == "video"]
    image_items = [PricingItemOut.model_validate(r) for r in rows if r.media_type == "image"]
    return PricingListResponse(
        video=video_items,
        image=image_items,
        daily_allowances={"video": DAILY_VIDEO_CREDITS, "image": DAILY_IMAGE_CREDITS},
    )


def quote_generation(
    db: Session,
    user_id: uuid.UUID,
    req: QuoteRequest,
    now: datetime | None = None,
    *,
    uses_personal_hf_token: bool | None = None,
) -> QuoteResponse:
    """Compute authoritative backend credit quote, affordability, and app-wide quota status."""
    current_time = _to_utc(now) if now else datetime.now(timezone.utc)
    pricing_key = _resolve_pricing_key(req)
    pricing = _get_active_pricing_row(db, pricing_key)

    using_personal_hf = (
        bool(uses_personal_hf_token)
        if uses_personal_hf_token is not None
        else (req.media_type == "video" and has_user_hf_token(db, user_id=user_id))
    )
    if req.media_type != "video":
        using_personal_hf = False

    balances = get_credit_balances(db, user_id, now=current_time)
    wallet = balances.video if req.media_type == "video" else balances.image
    daily_used = (
        balances.app_daily_usage.video_used
        if req.media_type == "video"
        else balances.app_daily_usage.image_used
    )
    daily_limit = (
        balances.app_daily_usage.video_limit
        if req.media_type == "video"
        else balances.app_daily_usage.image_limit
    )

    cf_used = balances.app_daily_usage.cf_neurons_used
    cf_limit = balances.app_daily_usage.cf_neurons_limit
    _, needed_neurons = _cf_neurons_for_quote(req)
    hf_used = balances.app_daily_usage.hf_gpu_seconds_used
    hf_limit = balances.app_daily_usage.hf_gpu_seconds_limit
    _, needed_gpu_seconds = _hf_gpu_seconds_for_quote(req)
    in_flight_gpu = (
        _count_in_flight_hf_gpu_seconds(db, current_time)
        if req.media_type == "video"
        else 0
    )

    can_afford = wallet.balance >= pricing.credit_cost
    neuron_quota_ok = (req.media_type != "image") or (cf_used + needed_neurons <= cf_limit)
    gpu_quota_ok = (
        (req.media_type != "video")
        or using_personal_hf
        or (hf_used + in_flight_gpu + needed_gpu_seconds <= hf_limit)
    )
    daily_quota_ok = using_personal_hf or (daily_used < daily_limit)
    quota_available = daily_quota_ok and neuron_quota_ok and gpu_quota_ok

    reason: str | None = None
    if not quota_available:
        reason = QUOTA_EXCEEDED_MESSAGE
    elif not can_afford:
        reason = INSUFFICIENT_CREDITS_MESSAGE

    return QuoteResponse(
        wallet_type=req.media_type,
        pricing_key=pricing.setting_key,
        credit_cost=pricing.credit_cost,
        current_balance=wallet.balance,
        balance_after=max(0, wallet.balance - pricing.credit_cost),
        can_afford=can_afford,
        quota_available=quota_available,
        reason=reason,
        daily_used=daily_used,
        daily_limit=daily_limit,
        cf_neurons_used=cf_used,
        cf_neurons_limit=cf_limit,
        hf_gpu_seconds_used=hf_used,
        hf_gpu_seconds_limit=hf_limit,
        using_personal_hf_token=using_personal_hf,
    )


def _job_type_for_quote(req: QuoteRequest) -> str:
    if req.media_type == "image":
        return "image_to_image" if req.quality == "standard_editing" else "text_to_image"
    return req.job_type or "text_to_video"


def reserve_generation_credits(
    db: Session,
    *,
    user_id: uuid.UUID,
    quote_req: QuoteRequest,
    original_prompt: str,
    idempotency_key: str,
    project_id: uuid.UUID | None = None,
    job_type_override: str | None = None,
    uses_personal_hf_token: bool = False,
    now: datetime | None = None,
) -> tuple[GenerationJob, int, bool]:
    """
    Atomically reserve credits for a generation job using database transactions,
    row locks (FOR UPDATE on Postgres, write guard on SQLite), conditional SQL
    balance deduction, app-wide daily limit checks, and idempotency keys.

    Returns (job, remaining_balance, replayed).
    """
    cleaned_key = idempotency_key.strip()
    if not cleaned_key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Idempotency-Key is required.",
        )

    current_time = _to_utc(now) if now else datetime.now(timezone.utc)
    scoped_key = f"{user_id}:{cleaned_key}"
    pricing_key = _resolve_pricing_key(quote_req)
    pricing = _get_active_pricing_row(db, pricing_key)
    wallet_type = quote_req.media_type
    job_type = job_type_override or _job_type_for_quote(quote_req)
    personal_hf = (wallet_type == "video") and bool(uses_personal_hf_token)

    with _dialect_write_guard(db):
        existing_job = db.scalar(
            select(GenerationJob).where(GenerationJob.idempotency_key == scoped_key)
        )
        if existing_job is not None:
            wallet = db.scalar(
                select(CreditWallet).where(
                    CreditWallet.user_id == user_id,
                    CreditWallet.wallet_type == wallet_type,
                )
            )
            return existing_job, int(wallet.balance if wallet else 0), True

        # Check app-wide daily generation limit with lock on system_settings (bypassed for video BYOK)
        if not personal_hf:
            daily_limit = _get_daily_limit(db, wallet_type, lock=True)
            daily_used = _count_daily_generations(db, wallet_type, current_time)
            if daily_used >= daily_limit:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=QUOTA_EXCEEDED_MESSAGE,
                )

        neuron_category, gen_neurons = _cf_neurons_for_quote(quote_req)
        if wallet_type == "image" and gen_neurons > 0:
            cf_limit = get_cf_neuron_limit(db, lock=True)
            cf_used, _ = get_cf_neuron_usage(db, now=current_time, lock=True)
            if cf_used + gen_neurons > cf_limit:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=QUOTA_EXCEEDED_MESSAGE,
                )

        _, gen_gpu_seconds = _hf_gpu_seconds_for_quote(quote_req, job_type_override=job_type)
        if wallet_type == "video" and gen_gpu_seconds > 0 and not personal_hf:
            hf_limit = get_hf_gpu_seconds_limit(db, lock=True)
            hf_used, _ = get_hf_gpu_seconds_usage(db, now=current_time, lock=True)
            in_flight_gpu = _count_in_flight_hf_gpu_seconds(db, current_time)
            if hf_used + in_flight_gpu + gen_gpu_seconds > hf_limit:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=QUOTA_EXCEEDED_MESSAGE,
                )

        # Lock user's specific wallet row
        wallet = db.scalar(
            select(CreditWallet)
            .where(
                CreditWallet.user_id == user_id,
                CreditWallet.wallet_type == wallet_type,
            )
            .with_for_update()
        )
        if wallet is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Credit wallet not initialized.",
            )

        reset_applied = apply_due_reset_to_wallet(db, wallet, current_time)
        if wallet.balance < pricing.credit_cost:
            if reset_applied:
                db.commit()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=INSUFFICIENT_CREDITS_MESSAGE,
            )

        # Atomic conditional balance deduction (prevents negative balance even under races)
        deduct_result = db.execute(
            update(CreditWallet)
            .where(
                CreditWallet.id == wallet.id,
                CreditWallet.balance >= pricing.credit_cost,
            )
            .values(
                balance=CreditWallet.balance - pricing.credit_cost,
                updated_at=current_time,
            )
        )
        if deduct_result.rowcount != 1:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=INSUFFICIENT_CREDITS_MESSAGE,
            )

        db.refresh(wallet)

        try:
            job = GenerationJob(
                user_id=user_id,
                project_id=project_id,
                job_type=job_type,
                status="preparing_prompt",
                original_prompt=original_prompt,
                uses_personal_hf_token=personal_hf,
                settings_json={
                    "pricing_key": pricing_key,
                    **quote_req.model_dump(exclude_none=True, exclude={"job_type"}),
                    **(
                        {"estimated_gpu_seconds": gen_gpu_seconds}
                        if wallet_type == "video" and gen_gpu_seconds > 0 and not personal_hf
                        else {}
                    ),
                    **({"used_personal_hf_token": True} if personal_hf else {}),
                },
                credit_cost=pricing.credit_cost,
                refunded=False,
                idempotency_key=scoped_key,
                created_at=current_time,
                updated_at=current_time,
            )
            db.add(job)
            db.flush()

            db.add(
                CreditLedger(
                    user_id=user_id,
                    wallet_id=wallet.id,
                    wallet_type=wallet_type,
                    entry_type="reserve",
                    amount_delta=-pricing.credit_cost,
                    balance_after=wallet.balance,
                    job_id=job.id,
                    idempotency_key=f"reserve:{job.id}",
                    description=f"Reserved {pricing.credit_cost} {wallet_type} credits ({pricing_key})",
                    created_at=current_time,
                )
            )
            if wallet_type == "image" and gen_neurons > 0:
                _add_daily_counter_in_tx(
                    db,
                    setting_key="daily_cf_neurons_usage",
                    value_field="neurons_used",
                    description="Daily Cloudflare Workers AI neuron counter (including safety & translation)",
                    category=neuron_category,
                    amount=gen_neurons,
                    now=current_time,
                )
            db.commit()
            db.refresh(job)
            return job, wallet.balance, False
        except IntegrityError:
            db.rollback()
            replayed_job = db.scalar(
                select(GenerationJob).where(GenerationJob.idempotency_key == scoped_key)
            )
            if replayed_job is None:
                raise
            current_wallet = db.scalar(
                select(CreditWallet).where(
                    CreditWallet.user_id == user_id,
                    CreditWallet.wallet_type == wallet_type,
                )
            )
            return replayed_job, int(current_wallet.balance if current_wallet else 0), True


def refund_failed_job(
    db: Session,
    *,
    job_id: uuid.UUID,
    user_id: uuid.UUID | None = None,
    error_message: str = "Generation job failed",
    target_status: str = "failed",
    now: datetime | None = None,
) -> tuple[GenerationJob, int, bool]:
    """
    Mark a job failed/cancelled and atomically refund exact reserved credits once and never twice.
    Protected by row locks + `GenerationJob.refunded` + unique `refund:{job_id}` ledger key.

    Returns (job, current_balance, refund_applied).
    """
    current_time = _to_utc(now) if now else datetime.now(timezone.utc)
    final_status = "cancelled" if target_status == "cancelled" else "failed"

    with _dialect_write_guard(db):
        job = db.scalar(
            select(GenerationJob)
            .where(GenerationJob.id == job_id)
            .with_for_update()
        )
        if job is None or (user_id is not None and job.user_id != user_id):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Generation job not found.",
            )

        wallet_type = "image" if job.job_type in IMAGE_JOB_TYPES else "video"
        wallet = db.scalar(
            select(CreditWallet)
            .where(
                CreditWallet.user_id == job.user_id,
                CreditWallet.wallet_type == wallet_type,
            )
            .with_for_update()
        )
        if wallet is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Credit wallet not found.",
            )

        refund_ledger_key = f"refund:{job.id}"
        existing_refund = db.scalar(
            select(CreditLedger).where(CreditLedger.idempotency_key == refund_ledger_key)
        )
        if job.refunded or existing_refund is not None:
            if not job.refunded:
                job.refunded = True
                job.status = final_status
                db.commit()
            return job, wallet.balance, False

        job.status = final_status
        job.refunded = True
        job.error_message = error_message
        job.completed_at = current_time
        job.updated_at = current_time

        if job.credit_cost > 0:
            db.execute(
                update(CreditWallet)
                .where(CreditWallet.id == wallet.id)
                .values(
                    balance=CreditWallet.balance + job.credit_cost,
                    updated_at=current_time,
                )
            )
            db.refresh(wallet)

            db.add(
                CreditLedger(
                    user_id=job.user_id,
                    wallet_id=wallet.id,
                    wallet_type=wallet_type,
                    entry_type="refund",
                    amount_delta=job.credit_cost,
                    balance_after=wallet.balance,
                    job_id=job.id,
                    idempotency_key=refund_ledger_key,
                    description=f"Exact refund for failed {job.job_type} job",
                    metadata_json={"reason": error_message},
                    created_at=current_time,
                )
            )

        db.commit()
        db.refresh(job)
        db.refresh(wallet)
        return job, wallet.balance, True
