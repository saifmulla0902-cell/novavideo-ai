import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.security import AuthenticatedUser, get_current_user
from app.db.session import get_db
from app.schemas.projects import (
    ProjectClipAddRequest,
    ProjectClipReorderRequest,
    ProjectClipUpdateRequest,
    ProjectCreateRequest,
    ProjectDeleteResponse,
    ProjectDetailOut,
    ProjectListResponse,
    ProjectUpdateRequest,
)
from app.services.generation_service import get_storage_service
from app.services.project_service import (
    add_clip_to_project,
    create_project,
    delete_project,
    get_project_detail,
    list_projects,
    remove_clip_from_project,
    reorder_project_clips,
    update_project,
    update_project_clip,
)
from app.services.storage_service import StorageService

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("", response_model=ProjectListResponse)
def list_user_projects(
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage_service: StorageService = Depends(get_storage_service),
) -> ProjectListResponse:
    """List projects owned by the authenticated user."""
    return list_projects(
        db,
        user_id=current_user.user_id,
        storage_service=storage_service,
    )


@router.post("", response_model=ProjectDetailOut, status_code=201)
def create_user_project(
    payload: ProjectCreateRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage_service: StorageService = Depends(get_storage_service),
) -> ProjectDetailOut:
    """Create a new custom workspace project."""
    return create_project(
        db,
        user_id=current_user.user_id,
        payload=payload,
        storage_service=storage_service,
    )


@router.get("/{project_id}", response_model=ProjectDetailOut)
def get_user_project_detail(
    project_id: uuid.UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage_service: StorageService = Depends(get_storage_service),
) -> ProjectDetailOut:
    """Fetch a single owned project and its ordered timeline clips."""
    return get_project_detail(
        db,
        user_id=current_user.user_id,
        project_id=project_id,
        storage_service=storage_service,
    )


@router.patch("/{project_id}", response_model=ProjectDetailOut)
def patch_user_project(
    project_id: uuid.UUID,
    payload: ProjectUpdateRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage_service: StorageService = Depends(get_storage_service),
) -> ProjectDetailOut:
    """Rename or update description for an owned project."""
    return update_project(
        db,
        user_id=current_user.user_id,
        project_id=project_id,
        payload=payload,
        storage_service=storage_service,
    )


@router.delete("/{project_id}", response_model=ProjectDeleteResponse)
def delete_user_project(
    project_id: uuid.UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectDeleteResponse:
    """Delete an owned custom project without deleting saved cloud media."""
    return delete_project(
        db,
        user_id=current_user.user_id,
        project_id=project_id,
    )


@router.post("/{project_id}/clips", response_model=ProjectDetailOut, status_code=201)
def add_clip(
    project_id: uuid.UUID,
    payload: ProjectClipAddRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage_service: StorageService = Depends(get_storage_service),
) -> ProjectDetailOut:
    """Append an existing saved image or video owned by the user to the project."""
    return add_clip_to_project(
        db,
        user_id=current_user.user_id,
        project_id=project_id,
        payload=payload,
        storage_service=storage_service,
    )


@router.put("/{project_id}/clips/reorder", response_model=ProjectDetailOut)
def reorder_clips(
    project_id: uuid.UUID,
    payload: ProjectClipReorderRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage_service: StorageService = Depends(get_storage_service),
) -> ProjectDetailOut:
    """Reorder every clip in a project safely using the supplied clip_ids sequence."""
    return reorder_project_clips(
        db,
        user_id=current_user.user_id,
        project_id=project_id,
        payload=payload,
        storage_service=storage_service,
    )


@router.patch("/{project_id}/clips/{clip_id}", response_model=ProjectDetailOut)
def update_clip(
    project_id: uuid.UUID,
    clip_id: uuid.UUID,
    payload: ProjectClipUpdateRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage_service: StorageService = Depends(get_storage_service),
) -> ProjectDetailOut:
    """Update basic non-destructive trim bounds on a project clip."""
    return update_project_clip(
        db,
        user_id=current_user.user_id,
        project_id=project_id,
        clip_id=clip_id,
        payload=payload,
        storage_service=storage_service,
    )


@router.delete("/{project_id}/clips/{clip_id}", response_model=ProjectDetailOut)
def remove_clip(
    project_id: uuid.UUID,
    clip_id: uuid.UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage_service: StorageService = Depends(get_storage_service),
) -> ProjectDetailOut:
    """Remove a clip from a project without deleting the underlying saved media asset."""
    return remove_clip_from_project(
        db,
        user_id=current_user.user_id,
        project_id=project_id,
        clip_id=clip_id,
        storage_service=storage_service,
    )
