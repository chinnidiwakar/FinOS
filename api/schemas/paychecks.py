from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field


class PaycheckCreate(BaseModel):
    label: str = Field(min_length=1, max_length=100)
    amount: Decimal = Field(gt=0)
    cadence: str = "monthly"  # monthly | biweekly | weekly
    next_date: date
    account_id: UUID | None = None


class PaycheckUpdate(BaseModel):
    label: str | None = None
    amount: Decimal | None = None
    cadence: str | None = None
    next_date: date | None = None
    account_id: UUID | None = None
    is_active: bool | None = None


class PaycheckRead(BaseModel):
    id: UUID
    label: str
    amount: Decimal
    cadence: str
    next_date: date
    account_id: UUID | None = None
    is_active: bool = True
    created_at: datetime
    updated_at: datetime


class CalendarFeedRead(BaseModel):
    token: str | None = None
    url: str | None = None
