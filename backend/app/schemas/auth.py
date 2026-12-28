import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str | None
    avatar_url: str | None
    auth_provider: str
    storage_used_bytes: int
    signup_cycle_anchor: datetime
    last_login_at: datetime
    created_at: datetime


class WalletOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    wallet_type: str
    balance: int
    daily_allowance: int
    cycle_started_at: datetime
    next_reset_at: datetime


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
