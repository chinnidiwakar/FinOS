"""Retirement / FIRE planner schemas (shared by /retirement and /reports/monte-carlo)."""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, Field


class RetirementPlanInput(BaseModel):
    current_age: int = Field(default=30, ge=18, le=90)
    retirement_age: int = Field(default=55, ge=20, le=95)
    life_expectancy: int = Field(default=85, ge=40, le=110)
    current_corpus: Decimal = Field(default=Decimal("0"), ge=0)
    monthly_contribution: Decimal = Field(default=Decimal("0"), ge=0)
    monthly_expense_today: Decimal = Field(default=Decimal("50000"), ge=0)
    expected_return_pct: Decimal = Field(default=Decimal("10.0"), ge=0, le=40)
    return_volatility_pct: Decimal = Field(default=Decimal("12.0"), ge=0, le=40)
    inflation_pct: Decimal = Field(default=Decimal("6.0"), ge=0, le=25)
    safe_withdrawal_pct: Decimal = Field(default=Decimal("4.0"), gt=0, le=15)


class ProjectionPoint(BaseModel):
    age: int
    year: int
    phase: str  # "accumulation" | "retirement"
    corpus: Decimal
    fire_target: Decimal
    annual_contribution: Decimal
    annual_expense_nominal: Decimal


class RetirementProjectionResponse(BaseModel):
    plan: RetirementPlanInput
    years_to_retirement: int
    fire_number: Decimal
    projected_corpus_at_retirement: Decimal
    surplus_or_shortfall: Decimal
    monthly_expense_at_retirement: Decimal
    years_corpus_lasts: int
    on_track: bool
    projection: list[ProjectionPoint]
