from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field


class CategoryVsNormal(BaseModel):
    category: str
    current: Decimal
    prior: Decimal
    normal: Decimal
    delta_vs_prior_pct: float | None = None
    delta_vs_normal_pct: float | None = None
    direction: str = "flat"  # "up" | "down" | "flat" (vs normal)


class SpendingVsNormal(BaseModel):
    month: str
    window: int
    current_total: Decimal
    prior_total: Decimal
    normal_total: Decimal
    normal_months: list[str] = []
    categories: list[CategoryVsNormal] = []
    coverage_note: str | None = None


class CategoryDelta(BaseModel):
    category: str
    current: Decimal
    previous: Decimal
    delta: Decimal
    delta_pct: float | None = None


class MerchantTotal(BaseModel):
    merchant: str
    total: Decimal
    count: int = 0


class ReportOverview(BaseModel):
    from_date: date
    to_date: date
    income: Decimal
    expense: Decimal
    net: Decimal
    savings_rate: float | None = None
    previous_income: Decimal
    previous_expense: Decimal
    previous_net: Decimal
    categories: list[CategoryDelta] = []
    top_merchants: list[MerchantTotal] = []


class MonthlyComparison(BaseModel):
    month: str
    previous_month: str
    income: Decimal
    expense: Decimal
    net: Decimal
    savings_rate: float | None = None
    previous_income: Decimal
    previous_expense: Decimal
    previous_net: Decimal
    categories: list[CategoryDelta] = []
    top_merchants: list[MerchantTotal] = []


class MonthlyTrendPoint(BaseModel):
    month: str
    income: Decimal
    expense: Decimal
    net: Decimal
    savings_rate: float | None = None


class ReportPresetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    report_type: str = Field(default="overview", max_length=40)
    params: dict = Field(default_factory=dict)


class ReportPresetRead(BaseModel):
    model_config = {"from_attributes": True}
    id: UUID
    name: str
    report_type: str
    params: dict
    created_at: datetime


class MonthlySnapshotRead(BaseModel):
    model_config = {"from_attributes": True}
    id: UUID
    month: str
    income: Decimal
    expense: Decimal
    net: Decimal
    savings_rate: float | None = None
    net_worth: Decimal | None = None
    payload: dict
    created_at: datetime
    updated_at: datetime
