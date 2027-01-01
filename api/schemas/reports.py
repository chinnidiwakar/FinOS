from decimal import Decimal

from pydantic import BaseModel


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
