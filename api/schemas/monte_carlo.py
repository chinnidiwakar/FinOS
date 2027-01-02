"""Monte Carlo retirement projection schemas."""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, Field

from api.schemas.retirement import RetirementPlanInput


class MonteCarloRequest(BaseModel):
    plan: RetirementPlanInput
    simulations: int = Field(default=2000, ge=100, le=5000)
    seed: int = Field(default=42, ge=0, le=2147483647)


class MonteCarloPoint(BaseModel):
    age: int
    year: int
    phase: str  # "accumulation" | "retirement"
    p10: Decimal
    p25: Decimal
    p50: Decimal
    p75: Decimal
    p90: Decimal
    fire_target: Decimal
    annual_contribution: Decimal
    annual_expense_nominal: Decimal


class MonteCarloResponse(BaseModel):
    plan: RetirementPlanInput
    simulations: int
    seed: int
    years_to_retirement: int
    fire_number: Decimal
    success_probability_pct: float
    median_corpus_at_retirement: Decimal
    p10_corpus_at_retirement: Decimal
    p90_corpus_at_retirement: Decimal
    probability_reaching_fire_target_pct: float
    median_years_corpus_lasts: int
    on_track_median: bool
    projection: list[MonteCarloPoint]
    assumptions_note: str
