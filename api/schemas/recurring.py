"""Schemas for the recurring-series API (/v1/recurring)."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel


class RecurringSeriesRead(BaseModel):
    model_config = {"from_attributes": True}

    id: UUID
    merchant_label: str
    direction: str = "expense"  # expense | income (recurring credit: salary, pension, rent)
    kind: str
    cadence: str
    confidence: str            # high | medium | uncertain
    status: str                # active | candidate | confirmed | rejected | dismissed
    typical_amount: Decimal
    amount_varies: bool
    occurrences: int
    months_seen: int
    median_gap_days: int | None
    first_seen: date | None
    last_seen: date | None
    next_expected: date | None
    suggested_category: str | None
    llm_verdict: str | None
    llm_reason: str | None
    last_detected_at: datetime | None


class RecurringList(BaseModel):
    active: list[RecurringSeriesRead]      # detector-confident or user-confirmed
    candidates: list[RecurringSeriesRead]  # awaiting human review


class RecurringVerdict(BaseModel):
    # 'confirmed' → yes, recurring; 'rejected' → not recurring; 'dismissed' → hide;
    # 'active' → un-dismiss / restore to the live list.
    status: str


class RecurringSyncResult(BaseModel):
    detected: int
    high: int
    medium: int
    uncertain: int
    adjudicated: int
