from datetime import date
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


class CounterpartyRead(BaseModel):
    model_config = {"from_attributes": True}
    id: UUID
    name: str
    relationship: str | None
    # Derived from transactions (never stored) — see api/routes/v1/counterparties.py.
    owed_to_you: Decimal = Decimal(0)   # receivable: lending + reimbursement
    held_by_you: Decimal = Decimal(0)   # payable: custody + borrowing + pass_through
    txn_count: int = 0
    last_txn_date: date | None = None


class CounterpartyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    relationship: str | None = Field(default=None, max_length=40)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("name must not be blank")
        return v


class CounterpartyUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    relationship: str | None = Field(default=None, max_length=40)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if not v:
            raise ValueError("name must not be blank")
        return v
