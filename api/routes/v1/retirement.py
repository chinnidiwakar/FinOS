"""Retirement / FIRE Planner routes (#14): save assumptions & compute year-by-year projection."""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from api.core.deps import DB, PersonID
from api.models.sure_advanced import RetirementPlan

router = APIRouter()


class RetirementPlanInput(BaseModel):
    current_age: int = Field(default=30, ge=18, le=90)
    retirement_age: int = Field(default=55, ge=20, le=95)
    life_expectancy: int = Field(default=85, ge=40, le=110)
    current_corpus: Decimal = Field(default=Decimal("0"), ge=0)
    monthly_contribution: Decimal = Field(default=Decimal("0"), ge=0)
    monthly_expense_today: Decimal = Field(default=Decimal("50000"), ge=0)
    expected_return_pct: Decimal = Field(default=Decimal("10.0"), ge=0, le=40)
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


def compute_retirement_projection(plan: RetirementPlanInput) -> RetirementProjectionResponse:
    """Pure deterministic year-by-year accumulation + drawdown projection."""
    ret_age = max(plan.retirement_age, plan.current_age + 1)
    life_exp = max(plan.life_expectancy, ret_age + 1)
    years_to_ret = ret_age - plan.current_age

    r = float(plan.expected_return_pct) / 100.0
    inf = float(plan.inflation_pct) / 100.0
    swr = float(plan.safe_withdrawal_pct) / 100.0

    # Nominal annual expense at retirement age
    annual_exp_today = float(plan.monthly_expense_today) * 12.0
    annual_exp_at_ret = annual_exp_today * ((1.0 + inf) ** years_to_ret)
    fire_number_f = annual_exp_at_ret / swr if swr > 0 else 0.0

    corpus = float(plan.current_corpus)
    annual_contrib = float(plan.monthly_contribution) * 12.0
    this_year = date.today().year

    points: list[ProjectionPoint] = []
    corpus_at_ret = corpus
    years_lasts = 0
    depleted = False

    for offset in range(0, (life_exp - plan.current_age) + 1):
        age = plan.current_age + offset
        yr = this_year + offset
        exp_nom = annual_exp_today * ((1.0 + inf) ** offset)
        target_nom = exp_nom / swr if swr > 0 else 0.0
        phase = "accumulation" if age < ret_age else "retirement"

        if age == ret_age:
            corpus_at_ret = corpus

        points.append(
            ProjectionPoint(
                age=age,
                year=yr,
                phase=phase,
                corpus=Decimal(str(round(max(0.0, corpus), 2))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
                fire_target=Decimal(str(round(target_nom, 2))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
                annual_contribution=Decimal(str(round(annual_contrib if phase == "accumulation" else 0.0, 2))).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                ),
                annual_expense_nominal=Decimal(str(round(exp_nom, 2))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            )
        )

        if phase == "accumulation":
            corpus = corpus * (1.0 + r) + annual_contrib
        else:
            if not depleted and corpus > 0:
                years_lasts += 1
            corpus = corpus * (1.0 + r) - exp_nom
            if corpus <= 0:
                corpus = 0.0
                depleted = True

    fire_dec = Decimal(str(round(fire_number_f, 2))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    proj_dec = Decimal(str(round(corpus_at_ret, 2))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    diff_dec = (proj_dec - fire_dec).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    monthly_ret_dec = Decimal(str(round(annual_exp_at_ret / 12.0, 2))).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

    return RetirementProjectionResponse(
        plan=plan,
        years_to_retirement=years_to_ret,
        fire_number=fire_dec,
        projected_corpus_at_retirement=proj_dec,
        surplus_or_shortfall=diff_dec,
        monthly_expense_at_retirement=monthly_ret_dec,
        years_corpus_lasts=years_lasts,
        on_track=proj_dec >= fire_dec,
        projection=points,
    )


def _row_to_input(row: RetirementPlan | None) -> RetirementPlanInput:
    if not row:
        return RetirementPlanInput()
    return RetirementPlanInput(
        current_age=row.current_age,
        retirement_age=row.retirement_age,
        life_expectancy=row.life_expectancy,
        current_corpus=row.current_corpus,
        monthly_contribution=row.monthly_contribution,
        monthly_expense_today=row.monthly_expense_today,
        expected_return_pct=row.expected_return_pct,
        inflation_pct=row.inflation_pct,
        safe_withdrawal_pct=row.safe_withdrawal_pct,
    )


@router.get("/plan", response_model=RetirementProjectionResponse)
async def get_retirement_plan(db: DB, person_id: PersonID):
    row = (
        await db.execute(select(RetirementPlan).where(RetirementPlan.person_id == person_id))
    ).scalar_one_or_none()
    return compute_retirement_projection(_row_to_input(row))


@router.put("/plan", response_model=RetirementProjectionResponse)
async def upsert_retirement_plan(body: RetirementPlanInput, db: DB, person_id: PersonID):
    row = (
        await db.execute(select(RetirementPlan).where(RetirementPlan.person_id == person_id))
    ).scalar_one_or_none()
    if row is None:
        row = RetirementPlan(person_id=person_id, **body.model_dump())
        db.add(row)
    else:
        for key, value in body.model_dump().items():
            setattr(row, key, value)
    await db.commit()
    await db.refresh(row)
    return compute_retirement_projection(_row_to_input(row))
