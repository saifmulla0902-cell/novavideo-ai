from datetime import datetime, timezone
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.db.models import GenerationJob, MediaAsset, Profile, Project, ProjectClip
from app.schemas.projects import (
    ProjectClipAddRequest,
    ProjectClipOut,
    ProjectClipReorderRequest,
    ProjectClipUpdateRequest,
    ProjectCreateRequest,
    ProjectDeleteResponse,
    ProjectDetailOut,
    ProjectListResponse,
    ProjectOut,
    ProjectUpdateRequest,
)
from app.services.generation_service import (
    _batch_sign_assets,
    _resolve_target_project,
    _to_media_out,
)
from app.services.storage_service import StorageService

# Positive offset avoids UNIQUE (project_id, position) & CHECK (position >= 0) collisions.
_REORDER_POSITION_OFFSET = 10_000


def _get_owned_project(
    db: Session,
    *,
    user_id: uuid.UUID,
    project_id: uuid.UUID,
    for_update: bool = False,
) -> Project:
    stmt = select(Project).where(Project.id == project_id, Project.user_id == user_id)
    if for_update:
        stmt = stmt.with_for_update()
    project = db.scalar(stmt)
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )
    return project


def _get_project_clip_rows(
    db: Session,
    *,
    project_id: uuid.UUID,
    user_id: uuid.UUID,
) -> list[tuple[ProjectClip, MediaAsset]]:
    return list(
        db.execute(
            select(ProjectClip, MediaAsset)
            .join(MediaAsset, ProjectClip.media_asset_id == MediaAsset.id)
            .where(
                ProjectClip.project_id == project_id,
                ProjectClip.user_id == user_id,
            )
            .order_by(ProjectClip.position.asc(), ProjectClip.created_at.asc())
        ).all()
    )


def _serialize_project_list_items(
    db: Session,
    projects: list[Project],
    storage_service: StorageService,
) -> list[ProjectOut]:
    if not projects:
        return []

    project_ids = [p.id for p in projects]
    count_rows = db.execute(
        select(ProjectClip.project_id, func.count(ProjectClip.id))
        .where(ProjectClip.project_id.in_(project_ids))
        .group_by(ProjectClip.project_id)
    ).all()
    counts_by_project: dict[uuid.UUID, int] = {pid: int(cnt) for pid, cnt in count_rows}

    clip_rows = db.execute(
        select(ProjectClip.project_id, MediaAsset)
        .join(MediaAsset, ProjectClip.media_asset_id == MediaAsset.id)
        .where(ProjectClip.project_id.in_(project_ids))
        .order_by(ProjectClip.project_id.asc(), ProjectClip.position.asc())
    ).all()

    first_asset_by_project: dict[uuid.UUID, MediaAsset] = {}
    for pid, asset in clip_rows:
        if pid not in first_asset_by_project:
            first_asset_by_project[pid] = asset

    cover_assets = list(first_asset_by_project.values())
    signed_urls = _batch_sign_assets(cover_assets, storage_service)

    results: list[ProjectOut] = []
    for project in projects:
        cover_asset = first_asset_by_project.get(project.id)
        cover_url = signed_urls.get(cover_asset.storage_path) if cover_asset else None
        results.append(
            ProjectOut(
                id=project.id,
                title=project.title,
                description=project.description,
                is_default=project.is_default,
                clip_count=counts_by_project.get(project.id, 0),
                cover_preview_url=cover_url,
                cover_media_type=cover_asset.media_type if cover_asset else None,
                created_at=project.created_at,
                updated_at=project.updated_at,
            )
        )
    return results


def _build_project_detail(
    db: Session,
    *,
    project: Project,
    user_id: uuid.UUID,
    storage_service: StorageService,
) -> ProjectDetailOut:
    rows = _get_project_clip_rows(db, project_id=project.id, user_id=user_id)
    assets = [asset for _, asset in rows]
    signed_urls = _batch_sign_assets(assets, storage_service)

    clips_out: list[ProjectClipOut] = []
    for clip, asset in rows:
        clips_out.append(
            ProjectClipOut(
                id=clip.id,
                project_id=clip.project_id,
                media_asset_id=clip.media_asset_id,
                position=clip.position,
                trim_start_seconds=clip.trim_start_seconds,
                trim_end_seconds=clip.trim_end_seconds,
                created_at=clip.created_at,
                updated_at=clip.updated_at,
                media=_to_media_out(asset, signed_urls),
            )
        )

    cover_clip = clips_out[0] if clips_out else None
    project_out = ProjectOut(
        id=project.id,
        title=project.title,
        description=project.description,
        is_default=project.is_default,
        clip_count=len(clips_out),
        cover_preview_url=cover_clip.media.preview_url if cover_clip else None,
        cover_media_type=cover_clip.media.media_type if cover_clip else None,
        created_at=project.created_at,
        updated_at=project.updated_at,
    )
    return ProjectDetailOut(project=project_out, clips=clips_out)


def _reassign_positions_safely(
    db: Session,
    ordered_clips: list[ProjectClip],
    *,
    now: datetime,
) -> None:
    if not ordered_clips:
        return
    for clip in ordered_clips:
        clip.position = int(clip.position) + _REORDER_POSITION_OFFSET
    db.flush()

    for idx, clip in enumerate(ordered_clips):
        clip.position = idx
        clip.updated_at = now
    db.flush()


def list_projects(
    db: Session,
    *,
    user_id: uuid.UUID,
    storage_service: StorageService,
) -> ProjectListResponse:
    if db.scalar(select(Profile.id).where(Profile.id == user_id)) is not None:
        _resolve_target_project(db, user_id, None)

    projects = list(
        db.scalars(
            select(Project)
            .where(Project.user_id == user_id)
            .order_by(Project.is_default.desc(), Project.updated_at.desc(), Project.created_at.desc())
        )
    )
    items = _serialize_project_list_items(db, projects, storage_service)
    return ProjectListResponse(items=items, total=len(items))


def create_project(
    db: Session,
    *,
    user_id: uuid.UUID,
    payload: ProjectCreateRequest,
    storage_service: StorageService,
) -> ProjectDetailOut:
    now = datetime.now(timezone.utc)
    project = Project(
        user_id=user_id,
        title=payload.title,
        description=payload.description,
        is_default=False,
        created_at=now,
        updated_at=now,
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return _build_project_detail(
        db, project=project, user_id=user_id, storage_service=storage_service
    )


def get_project_detail(
    db: Session,
    *,
    user_id: uuid.UUID,
    project_id: uuid.UUID,
    storage_service: StorageService,
) -> ProjectDetailOut:
    project = _get_owned_project(db, user_id=user_id, project_id=project_id)
    return _build_project_detail(
        db, project=project, user_id=user_id, storage_service=storage_service
    )


def update_project(
    db: Session,
    *,
    user_id: uuid.UUID,
    project_id: uuid.UUID,
    payload: ProjectUpdateRequest,
    storage_service: StorageService,
) -> ProjectDetailOut:
    project = _get_owned_project(
        db, user_id=user_id, project_id=project_id, for_update=True
    )
    changed = False
    if "title" in payload.model_fields_set:
        if payload.title is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Project title cannot be empty.",
            )
        project.title = payload.title
        changed = True
    if "description" in payload.model_fields_set:
        project.description = payload.description
        changed = True

    if changed:
        project.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(project)

    return _build_project_detail(
        db, project=project, user_id=user_id, storage_service=storage_service
    )


def delete_project(
    db: Session,
    *,
    user_id: uuid.UUID,
    project_id: uuid.UUID,
) -> ProjectDeleteResponse:
    """
    Delete a custom project container while preserving every MediaAsset and cloud file.
    Media references to project_id are detached (NULL) rather than deleting user assets.
    """
    project = _get_owned_project(
        db, user_id=user_id, project_id=project_id, for_update=True
    )
    if project.is_default:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Default project 'My First Project' cannot be deleted.",
        )

    removed_clips = int(
        db.scalar(
            select(func.count(ProjectClip.id)).where(
                ProjectClip.project_id == project_id
            )
        )
        or 0
    )
    detached_media = int(
        db.scalar(
            select(func.count(MediaAsset.id)).where(
                MediaAsset.project_id == project_id
            )
        )
        or 0
    )

    # Match ON DELETE SET NULL explicitly across PostgreSQL and SQLite test sessions.
    db.execute(
        update(MediaAsset)
        .where(MediaAsset.project_id == project_id)
        .values(project_id=None)
    )
    db.execute(
        update(GenerationJob)
        .where(GenerationJob.project_id == project_id)
        .values(project_id=None)
    )
    db.flush()

    db.delete(project)
    db.commit()

    return ProjectDeleteResponse(
        deleted_project_id=project_id,
        detached_media_count=detached_media,
        removed_clip_links_count=removed_clips,
        media_deleted=False,
    )


def add_clip_to_project(
    db: Session,
    *,
    user_id: uuid.UUID,
    project_id: uuid.UUID,
    payload: ProjectClipAddRequest,
    storage_service: StorageService,
) -> ProjectDetailOut:
    project = _get_owned_project(
        db, user_id=user_id, project_id=project_id, for_update=True
    )
    asset = db.scalar(
        select(MediaAsset).where(
            MediaAsset.id == payload.media_asset_id,
            MediaAsset.user_id == user_id,
        )
    )
    if asset is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Media asset not found.",
        )

    max_position = db.scalar(
        select(func.max(ProjectClip.position)).where(ProjectClip.project_id == project_id)
    )
    next_position = (int(max_position) + 1) if max_position is not None else 0

    now = datetime.now(timezone.utc)
    clip = ProjectClip(
        project_id=project_id,
        user_id=user_id,
        media_asset_id=asset.id,
        position=next_position,
        trim_start_seconds=payload.trim_start_seconds,
        trim_end_seconds=payload.trim_end_seconds,
        created_at=now,
        updated_at=now,
    )
    db.add(clip)
    project.updated_at = now
    db.commit()
    db.refresh(project)

    return _build_project_detail(
        db, project=project, user_id=user_id, storage_service=storage_service
    )


def reorder_project_clips(
    db: Session,
    *,
    user_id: uuid.UUID,
    project_id: uuid.UUID,
    payload: ProjectClipReorderRequest,
    storage_service: StorageService,
) -> ProjectDetailOut:
    project = _get_owned_project(
        db, user_id=user_id, project_id=project_id, for_update=True
    )
    existing = list(
        db.scalars(
            select(ProjectClip)
            .where(
                ProjectClip.project_id == project_id,
                ProjectClip.user_id == user_id,
            )
            .order_by(ProjectClip.position.asc())
        )
    )
    existing_by_id = {clip.id: clip for clip in existing}

    if len(payload.clip_ids) != len(existing) or set(payload.clip_ids) != set(existing_by_id.keys()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reorder list must contain every clip currently in this project once.",
        )

    now = datetime.now(timezone.utc)
    ordered_clips = [existing_by_id[cid] for cid in payload.clip_ids]
    _reassign_positions_safely(db, ordered_clips, now=now)

    project.updated_at = now
    db.commit()
    db.refresh(project)

    return _build_project_detail(
        db, project=project, user_id=user_id, storage_service=storage_service
    )


def update_project_clip(
    db: Session,
    *,
    user_id: uuid.UUID,
    project_id: uuid.UUID,
    clip_id: uuid.UUID,
    payload: ProjectClipUpdateRequest,
    storage_service: StorageService,
) -> ProjectDetailOut:
    project = _get_owned_project(
        db, user_id=user_id, project_id=project_id, for_update=True
    )
    clip = db.scalar(
        select(ProjectClip).where(
            ProjectClip.id == clip_id,
            ProjectClip.project_id == project_id,
            ProjectClip.user_id == user_id,
        )
    )
    if clip is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project clip not found.",
        )

    new_start = (
        payload.trim_start_seconds
        if "trim_start_seconds" in payload.model_fields_set and payload.trim_start_seconds is not None
        else clip.trim_start_seconds
    )
    if "trim_start_seconds" in payload.model_fields_set and payload.trim_start_seconds is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="trim_start_seconds cannot be null.",
        )

    new_end = (
        payload.trim_end_seconds
        if "trim_end_seconds" in payload.model_fields_set
        else clip.trim_end_seconds
    )

    if new_end is not None and new_end < new_start:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="trim_end_seconds must be greater than or equal to trim_start_seconds.",
        )

    now = datetime.now(timezone.utc)
    clip.trim_start_seconds = new_start
    clip.trim_end_seconds = new_end
    clip.updated_at = now
    project.updated_at = now
    db.commit()
    db.refresh(project)

    return _build_project_detail(
        db, project=project, user_id=user_id, storage_service=storage_service
    )


def remove_clip_from_project(
    db: Session,
    *,
    user_id: uuid.UUID,
    project_id: uuid.UUID,
    clip_id: uuid.UUID,
    storage_service: StorageService,
) -> ProjectDetailOut:
    """Remove a clip entry from a project timeline without deleting the underlying MediaAsset."""
    project = _get_owned_project(
        db, user_id=user_id, project_id=project_id, for_update=True
    )
    clip = db.scalar(
        select(ProjectClip).where(
            ProjectClip.id == clip_id,
            ProjectClip.project_id == project_id,
            ProjectClip.user_id == user_id,
        )
    )
    if clip is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project clip not found.",
        )

    db.delete(clip)
    db.flush()

    remaining = list(
        db.scalars(
            select(ProjectClip)
            .where(
                ProjectClip.project_id == project_id,
                ProjectClip.user_id == user_id,
            )
            .order_by(ProjectClip.position.asc())
        )
    )
    now = datetime.now(timezone.utc)
    _reassign_positions_safely(db, remaining, now=now)

    project.updated_at = now
    db.commit()
    db.refresh(project)

    return _build_project_detail(
        db, project=project, user_id=user_id, storage_service=storage_service
    )
