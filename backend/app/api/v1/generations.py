import uuid
from typing import Literal

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.rate_limit import enforce_generation_rate_limit
from app.core.security import AuthenticatedUser, get_current_user
from app.db.session import get_db
from app.providers.base import MAX_UPLOAD_IMAGE_BYTES, ImageProvider, VideoProvider
from app.schemas.credits import QuoteRequest, QuoteResponse
from app.schemas.generations import (
    GenerationCreateResponse,
    GenerationListResponse,
    GenerationStatusResponse,
    ImageCapabilitiesResponse,
    ImageEditCapabilitiesResponse,
    ImageGenerationRequest,
    VideoCapabilitiesResponse,
    VideoGenerationRequest,
    VideoI2VCapabilitiesResponse,
)
from app.services.credit_service import quote_generation
from app.services.generation_service import (
    cancel_generation_job,
    get_generation_job,
    get_image_capabilities,
    get_image_edit_capabilities,
    get_image_provider,
    get_ltx_video_provider,
    get_prompt_assistant,
    get_session_factory,
    get_storage_service,
    get_video_capabilities,
    get_video_i2v_capabilities,
    get_video_i2v_provider,
    get_video_provider,
    list_generation_jobs,
    process_image_edit_generation_job,
    process_image_generation_job,
    process_video_generation_job,
    process_video_i2v_generation_job,
    submit_image_edit_generation,
    submit_image_generation,
    submit_video_generation,
    submit_video_i2v_generation,
)
from app.services.storage_service import StorageService

router = APIRouter(prefix="/generations", tags=["generations"])


@router.post("/quote", response_model=QuoteResponse)
def create_generation_quote(
    payload: QuoteRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> QuoteResponse:
    """Calculate backend credit cost, affordability, and app-wide quota status."""
    return quote_generation(db, current_user.user_id, payload)


@router.get("/image/capabilities", response_model=ImageCapabilitiesResponse)
def image_capabilities(
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    image_provider: ImageProvider = Depends(get_image_provider),
) -> ImageCapabilitiesResponse:
    """Expose supported qualities, aspect ratios, and configuration state for connected image model."""
    return get_image_capabilities(db, current_user.user_id, image_provider)


@router.get("/image-edit/capabilities", response_model=ImageEditCapabilitiesResponse)
def image_edit_capabilities(
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    image_provider: ImageProvider = Depends(get_image_provider),
) -> ImageEditCapabilitiesResponse:
    """Expose supported upload constraints, aspect ratios, pricing, and neuron quota for FLUX.2 klein."""
    return get_image_edit_capabilities(db, current_user.user_id, image_provider)


@router.get("/video/capabilities", response_model=VideoCapabilitiesResponse)
def video_capabilities(
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    video_provider: VideoProvider = Depends(get_video_provider),
    video_i2v_provider: VideoProvider = Depends(get_video_i2v_provider),
    ltx_video_provider: VideoProvider = Depends(get_ltx_video_provider),
) -> VideoCapabilitiesResponse:
    """Expose verified durations, resolutions, aspect ratios, and quota state for connected video Spaces."""
    return get_video_capabilities(
        db, current_user.user_id, video_provider, video_i2v_provider, ltx_video_provider
    )


@router.get("/video-i2v/capabilities", response_model=VideoI2VCapabilitiesResponse)
def video_i2v_capabilities(
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    video_i2v_provider: VideoProvider = Depends(get_video_i2v_provider),
    vision_provider: ImageProvider = Depends(get_image_provider),
    ltx_video_provider: VideoProvider = Depends(get_ltx_video_provider),
) -> VideoI2VCapabilitiesResponse:
    """Expose upload constraints, GPU/neuron limits, and capabilities for Image-to-Video Spaces."""
    return get_video_i2v_capabilities(
        db,
        current_user.user_id,
        video_i2v_provider,
        vision_provider,
        ltx_video_provider,
    )


@router.post(
    "/image",
    response_model=GenerationCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(enforce_generation_rate_limit)],
)
def create_image_generation(
    payload: ImageGenerationRequest,
    background_tasks: BackgroundTasks,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    image_provider: ImageProvider = Depends(get_image_provider),
    storage_service: StorageService = Depends(get_storage_service),
    session_factory: sessionmaker[Session] = Depends(get_session_factory),
) -> GenerationCreateResponse:
    """Queue a persistent Text-to-Image generation job with atomic credit reservation."""
    response, should_enqueue = submit_image_generation(
        db,
        user_id=current_user.user_id,
        payload=payload,
        idempotency_key=idempotency_key,
        image_provider=image_provider,
        storage_service=storage_service,
    )
    if should_enqueue:
        background_tasks.add_task(
            process_image_generation_job,
            response.job.id,
            session_factory=session_factory,
            image_provider=image_provider,
            storage_service=storage_service,
        )
    return response


@router.post(
    "/image-edit",
    response_model=GenerationCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(enforce_generation_rate_limit)],
)
async def create_image_edit_generation(
    background_tasks: BackgroundTasks,
    image: UploadFile = File(...),
    prompt: str = Form(...),
    aspect_ratio: str = Form("1:1"),
    confirm_image_rights: bool = Form(False),
    project_id: uuid.UUID | None = Form(None),
    seed: int | None = Form(None),
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    image_provider: ImageProvider = Depends(get_image_provider),
    storage_service: StorageService = Depends(get_storage_service),
    session_factory: sessionmaker[Session] = Depends(get_session_factory),
) -> GenerationCreateResponse:
    """Queue a persistent Image-to-Image edit using FLUX.2 klein with strict safety & 5 credits."""
    raw_bytes = await image.read(MAX_UPLOAD_IMAGE_BYTES + 1)
    if len(raw_bytes) > MAX_UPLOAD_IMAGE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Uploaded image exceeds the 10 MB limit. No credits were charged.",
        )

    response, should_enqueue, prepared_bytes, prepared_mime = submit_image_edit_generation(
        db,
        user_id=current_user.user_id,
        raw_prompt=prompt,
        raw_image_bytes=raw_bytes,
        aspect_ratio=aspect_ratio,
        confirm_image_rights=confirm_image_rights,
        project_id=project_id,
        seed=seed,
        idempotency_key=idempotency_key,
        image_provider=image_provider,
        storage_service=storage_service,
    )
    if should_enqueue:
        background_tasks.add_task(
            process_image_edit_generation_job,
            response.job.id,
            session_factory=session_factory,
            image_provider=image_provider,
            storage_service=storage_service,
            source_image_bytes=prepared_bytes,
            source_mime_type=prepared_mime,
        )
    return response


@router.post(
    "/video",
    response_model=GenerationCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(enforce_generation_rate_limit)],
)
def create_video_generation(
    payload: VideoGenerationRequest,
    background_tasks: BackgroundTasks,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    video_provider: VideoProvider = Depends(get_video_provider),
    video_i2v_provider: VideoProvider = Depends(get_video_i2v_provider),
    ltx_video_provider: VideoProvider = Depends(get_ltx_video_provider),
    prompt_assistant: ImageProvider = Depends(get_prompt_assistant),
    storage_service: StorageService = Depends(get_storage_service),
    session_factory: sessionmaker[Session] = Depends(get_session_factory),
    settings: Settings = Depends(get_settings),
) -> GenerationCreateResponse:
    """Queue a persistent Text-to-Video generation job executed sequentially (concurrency=1)."""
    response, should_enqueue = submit_video_generation(
        db,
        user_id=current_user.user_id,
        payload=payload,
        idempotency_key=idempotency_key,
        video_provider=video_provider,
        storage_service=storage_service,
        prompt_assistant=prompt_assistant,
        video_i2v_provider=video_i2v_provider,
        ltx_video_provider=ltx_video_provider,
        settings=settings,
    )
    if should_enqueue:
        background_tasks.add_task(
            process_video_generation_job,
            response.job.id,
            session_factory=session_factory,
            video_provider=video_provider,
            storage_service=storage_service,
            video_i2v_provider=video_i2v_provider,
            ltx_video_provider=ltx_video_provider,
            settings=settings,
        )
    return response


@router.post(
    "/video-i2v",
    response_model=GenerationCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(enforce_generation_rate_limit)],
)
async def create_video_i2v_generation(
    background_tasks: BackgroundTasks,
    image: UploadFile = File(...),
    prompt: str = Form(...),
    enhanced_prompt: str | None = Form(None),
    negative_prompt: str | None = Form(None),
    engine: Literal["wan", "ltx"] = Form("wan"),
    duration_seconds: int = Form(4),
    resolution: str = Form("480p"),
    aspect_ratio: str = Form("auto"),
    steps: int = Form(4, ge=4, le=8),
    guidance_scale: float = Form(1.0, ge=1.0, le=5.0),
    guidance_scale_2: float | None = Form(None, ge=1.0, le=5.0),
    confirm_image_rights: bool = Form(False),
    project_id: uuid.UUID | None = Form(None),
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    video_i2v_provider: VideoProvider = Depends(get_video_i2v_provider),
    ltx_video_provider: VideoProvider = Depends(get_ltx_video_provider),
    vision_provider: ImageProvider = Depends(get_image_provider),
    storage_service: StorageService = Depends(get_storage_service),
    session_factory: sessionmaker[Session] = Depends(get_session_factory),
    settings: Settings = Depends(get_settings),
) -> GenerationCreateResponse:
    """Queue a persistent Image-to-Video generation job executed sequentially (concurrency=1)."""
    raw_bytes = await image.read(MAX_UPLOAD_IMAGE_BYTES + 1)
    if len(raw_bytes) > MAX_UPLOAD_IMAGE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Uploaded image exceeds the 10 MB limit. No credits were charged.",
        )

    response, should_enqueue, prepared_bytes = submit_video_i2v_generation(
        db,
        user_id=current_user.user_id,
        raw_prompt=prompt,
        enhanced_prompt=enhanced_prompt,
        negative_prompt=negative_prompt,
        raw_image_bytes=raw_bytes,
        duration_seconds=duration_seconds,
        resolution=resolution,
        engine=engine,
        aspect_ratio=aspect_ratio,
        steps=steps,
        guidance_scale=guidance_scale,
        guidance_scale_2=guidance_scale_2,
        confirm_image_rights=confirm_image_rights,
        project_id=project_id,
        idempotency_key=idempotency_key,
        video_i2v_provider=video_i2v_provider,
        vision_client=vision_provider,
        storage_service=storage_service,
        ltx_video_provider=ltx_video_provider,
        settings=settings,
    )
    if should_enqueue:
        background_tasks.add_task(
            process_video_i2v_generation_job,
            response.job.id,
            session_factory=session_factory,
            video_i2v_provider=video_i2v_provider,
            storage_service=storage_service,
            source_image_bytes=prepared_bytes,
            ltx_video_provider=ltx_video_provider,
            settings=settings,
        )
    return response


@router.get("", response_model=GenerationListResponse)
def list_user_generations(
    media_type: str = Query(default="all"),
    status_filter: str = Query(default="all", alias="status"),
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage_service: StorageService = Depends(get_storage_service),
) -> GenerationListResponse:
    """List generation jobs strictly owned by the authenticated user."""
    return list_generation_jobs(
        db,
        user_id=current_user.user_id,
        media_type=media_type,
        status_filter=status_filter,
        limit=limit,
        offset=offset,
        storage_service=storage_service,
    )


@router.get("/{job_id}", response_model=GenerationStatusResponse)
def get_user_generation_detail(
    job_id: uuid.UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage_service: StorageService = Depends(get_storage_service),
) -> GenerationStatusResponse:
    """Retrieve full details for a single generation job owned by the user."""
    return get_generation_job(
        db,
        user_id=current_user.user_id,
        job_id=job_id,
        storage_service=storage_service,
    )


@router.get("/{job_id}/status", response_model=GenerationStatusResponse)
def get_user_generation_status(
    job_id: uuid.UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage_service: StorageService = Depends(get_storage_service),
) -> GenerationStatusResponse:
    """Poll real database job status and completed signed preview URL."""
    return get_generation_job(
        db,
        user_id=current_user.user_id,
        job_id=job_id,
        storage_service=storage_service,
    )


@router.post("/{job_id}/cancel", response_model=GenerationStatusResponse)
def cancel_user_generation(
    job_id: uuid.UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage_service: StorageService = Depends(get_storage_service),
) -> GenerationStatusResponse:
    """Cancel a queued job owned by the user and issue a single exact refund."""
    return cancel_generation_job(
        db,
        user_id=current_user.user_id,
        job_id=job_id,
        storage_service=storage_service,
    )
