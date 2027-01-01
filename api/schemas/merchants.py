from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from api.schemas.transactions import TransactionRead


class MerchantSelection(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=200)


class MerchantMatches(BaseModel):
    items: list[TransactionRead]
    total: int


class MerchantApplied(BaseModel):
    updated: int


class _MerchantInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    @field_validator("aliases", "canonical_name", check_fields=False)
    @classmethod
    def reject_null(cls, value):
        if value is None:
            raise ValueError("Use a name or an alias list, not null")
        if isinstance(value, list):
            return list(dict.fromkeys(s for s in value if s))
        return value


class MerchantCreate(_MerchantInput):
    canonical_name: str = Field(min_length=1, max_length=120)
    default_category: str | None = None
    default_subcategory: str | None = None
    aliases: list[str] = Field(default_factory=list)
    logo_url: str | None = None


class MerchantUpdate(_MerchantInput):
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
