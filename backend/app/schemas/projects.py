import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.common import UTCDatetime
from app.schemas.generations import MediaAssetOut


class ProjectCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=500)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Project title cannot be empty.")
        return cleaned

    @field_validator("description")
    @classmethod
    def clean_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class ProjectUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=500)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Project title cannot be empty.")
        return cleaned

    @field_validator("description")
    @classmethod
    def clean_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class ProjectClipAddRequest(BaseModel):
    media_asset_id: uuid.UUID
    trim_start_seconds: float = Field(default=0.0, ge=0.0)
    trim_end_seconds: float | None = Field(default=None, ge=0.0)

    @model_validator(mode="after")
    def validate_trim_range(self) -> "ProjectClipAddRequest":
        if (
            self.trim_end_seconds is not None
            and self.trim_end_seconds < self.trim_start_seconds
        ):
            raise ValueError("trim_end_seconds must be greater than or equal to trim_start_seconds.")
        return self


class ProjectClipUpdateRequest(BaseModel):
    trim_start_seconds: float | None = Field(default=None, ge=0.0)
    trim_end_seconds: float | None = Field(default=None, ge=0.0)

    @model_validator(mode="after")
    def validate_partial_trim_range(self) -> "ProjectClipUpdateRequest":
        if (
            self.trim_start_seconds is not None
            and self.trim_end_seconds is not None
            and self.trim_end_seconds < self.trim_start_seconds
        ):
            raise ValueError("trim_end_seconds must be greater than or equal to trim_start_seconds.")
        return self


class ProjectClipReorderRequest(BaseModel):
    clip_ids: list[uuid.UUID] = Field(min_length=1)

    @field_validator("clip_ids")
    @classmethod
    def validate_unique_clip_ids(cls, value: list[uuid.UUID]) -> list[uuid.UUID]:
        if len(set(value)) != len(value):
            raise ValueError("Duplicate clip IDs are not allowed when reordering.")
        return value


class ProjectClipOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    media_asset_id: uuid.UUID
    position: int
    trim_start_seconds: float
    trim_end_seconds: float | None
    created_at: UTCDatetime
    updated_at: UTCDatetime
    media: MediaAssetOut


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    description: str | None
    is_default: bool
    clip_count: int = 0
    cover_preview_url: str | None = None
    cover_media_type: str | None = None
    created_at: UTCDatetime
    updated_at: UTCDatetime


class ProjectListResponse(BaseModel):
    items: list[ProjectOut]
    total: int


class ProjectDetailOut(BaseModel):
    project: ProjectOut
    clips: list[ProjectClipOut]


class ProjectDeleteResponse(BaseModel):
    deleted_project_id: uuid.UUID
    detached_media_count: int
    removed_clip_links_count: int
    media_deleted: bool = False
