from datetime import date
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field


class FxRateRead(BaseModel):
    model_config = {"from_attributes": True}
    id: UUID | None = None
    base: str
    quote: str
    rate: Decimal
    as_of_date: date
    source: str


class FxRateSetRequest(BaseModel):
    rate: Decimal = Field(gt=0)
    quote: str = "INR"
    as_of_date: date | None = None


class FxRefreshResult(BaseModel):
    written: int


class FxConvertResult(BaseModel):
    amount: Decimal
    from_currency: str
    to_currency: str
    converted_amount: Decimal
    rate: Decimal | None = None
    missing: bool = False


class FxPreferenceRead(BaseModel):
    display_currency: str


class FxPreferenceUpdate(BaseModel):
    display_currency: str = Field(min_length=3, max_length=3)
