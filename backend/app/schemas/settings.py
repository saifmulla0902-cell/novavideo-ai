from pydantic import BaseModel, Field

from app.schemas.common import UTCDatetime


class HFTokenStatusResponse(BaseModel):
    has_hf_token: bool
    encryption_configured: bool
    updated_at: UTCDatetime | None = None


class HFTokenSaveRequest(BaseModel):
    hf_token: str = Field(min_length=1, max_length=256)
