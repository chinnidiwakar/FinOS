from datetime import date
from decimal import Decimal
from uuid import UUID
from pydantic import BaseModel


class HoldingRead(BaseModel):
    id: UUID
    holding_type: str
    nickname: str
    institution: str | None
    currency: str
    is_asset: bool
    is_active: bool
    metadata: dict = {}
    current_balance: Decimal | None = None
    current_balance_inr: Decimal | None = None
    fx_missing: bool = False
    balance_as_of: date | None = None
    reconciled: int | None = None  # set on create when a matching ingest backlog was just recovered


class HoldingCreate(BaseModel):
    holding_type: str
    nickname: str
    institution: str | None = None
    currency: str = "INR"
    is_asset: bool = True
    metadata: dict = {}


class HoldingUpdate(BaseModel):
    nickname: str | None = None
    institution: str | None = None
    is_active: bool | None = None
    metadata: dict | None = None


class HoldingValuationCreate(BaseModel):
    value: Decimal
    as_of_date: date | None = None
