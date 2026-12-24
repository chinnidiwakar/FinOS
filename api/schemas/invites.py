from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class InviteCodeCreate(BaseModel):
    label: str | None = Field(default=None, max_length=100)
    max_uses: int = Field(default=5, ge=1, le=500)
    expires_in_days: int | None = Field(default=7, ge=1, le=365)


class InviteCodeRead(BaseModel):
    model_config = {"from_attributes": True}

    id: UUID
    code_prefix: str
    label: str | None
    max_uses: int
    use_count: int
    expires_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime
    status: str = "active"  # active | revoked | expired | exhausted


class InviteCodeCreated(InviteCodeRead):
    code: str  # plaintext returned once at creation


class SignupSettingsRead(BaseModel):
    signups_enabled: bool
    env_code_configured: bool


class SignupSettingsUpdate(BaseModel):
    signups_enabled: bool
