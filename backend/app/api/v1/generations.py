import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Query, status
from sqlalchemy.orm import Session, sessionmaker

from app.core.security import AuthenticatedUser, get_current_user
from app.db.session import get_db
from app.providers.base import ImageProvider
from app.schemas.credits import QuoteRequest, QuoteResponse
from app.schemas.generations import (
    GenerationCreateResponse,
    GenerationListResponse,
    GenerationStatusResponse,
    ImageCapabilitiesResponse,
    ImageGenerationRequest,
)
from app.services.credit_service import quote_generation
from app.services.generation_service import (
    get_generation_job,
    get_image_capabilities,
    get_image_provider,
    get_session_factory,
    get_storage_service,
    list_generation_jobs,
    process_image_generation_job,
    submit_image_generation,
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


@router.post(
    "/image",
    response_model=GenerationCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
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
