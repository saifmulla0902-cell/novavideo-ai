import uuid

from pydantic import BaseModel, ConfigDict

from app.schemas.common import UTCDatetime


class ProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str | None
    avatar_url: str | None
    auth_provider: str
    storage_used_bytes: int
    signup_cycle_anchor: UTCDatetime
    last_login_at: UTCDatetime
    created_at: UTCDatetime


class WalletOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    wallet_type: str
    balance: int
    daily_allowance: int
    cycle_started_at: UTCDatetime
    next_reset_at: UTCDatetime


class WalletsSummaryOut(BaseModel):
    video: WalletOut
    image: WalletOut


class DefaultProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    is_default: bool


class AuthUserStateResponse(BaseModel):
    profile: ProfileOut
    roles: list[str]
    wallets: WalletsSummaryOut
    default_project: DefaultProjectOut | None


class AuthSyncResponse(AuthUserStateResponse):
    first_login_created: bool
