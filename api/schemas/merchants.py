from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class MerchantCreate(BaseModel):
    canonical_name: str = Field(min_length=1, max_length=120)
    default_category: str | None = None
    default_subcategory: str | None = None
    aliases: list[str] = Field(default_factory=list)
    logo_url: str | None = None


class MerchantUpdate(BaseModel):
    canonical_name: str | None = Field(default=None, min_length=1, max_length=120)
    default_category: str | None = None
    default_subcategory: str | None = None
    aliases: list[str] | None = None
    logo_url: str | None = None


class MerchantRead(BaseModel):
    model_config = {"from_attributes": True}
    id: UUID
    person_id: UUID | None = None
    canonical_name: str
    default_category: str | None
    default_subcategory: str | None
    aliases: list[str]
    logo_url: str | None
    created_at: datetime
