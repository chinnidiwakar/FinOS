"""Retirement Monte Carlo simulation — seeded annual log-normal returns.

Pure, stateless engine behind ``POST /v1/reports/monte-carlo``. Mirrors the
deterministic retirement projection timing (``api/routes/v1/retirement.py``)
so a zero-volatility run lines up with the deterministic FIRE projection.
"""

from __future__ import annotations

import math
import random
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from api.schemas.monte_carlo import MonteCarloPoint, MonteCarloResponse
from api.schemas.retirement import RetirementPlanInput

DEFAULT_SIMULATIONS = 2000
DEFAULT_SEED = 42
_CENT = Decimal("0.01")


def _money(value: float) -> Decimal:
    return Decimal(str(round(float(value), 2))).quantize(_CENT, rounding=ROUND_HALF_UP)


def percentile(sorted_values: list[float], q: float) -> float:
    """Linear-interpolation percentile over an already sorted list."""
    n = len(sorted_values)
    if n == 0:
        return 0.0
    if n == 1:
        return sorted_values[0]
    pos = (n - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_values[lo]
    weight = pos - lo
    return sorted_values[lo] * (1.0 - weight) + sorted_values[hi] * weight


def simulate_retirement_monte_carlo(
    plan: RetirementPlanInput,
    simulations: int = DEFAULT_SIMULATIONS,
    seed: int = DEFAULT_SEED,
) -> MonteCarloResponse:
    """Simulate accumulation + drawdown with annual log-normal returns.

    A simulation is a success when the corpus funds every retirement year
    through life expectancy. Money figures remain nominal INR, matching the
    existing deterministic projection.
    """
    if simulations < 1:
        raise ValueError("simulations must be >= 1")

    ret_age = max(plan.retirement_age, plan.current_age + 1)
    life_exp = max(plan.life_expectancy, ret_age + 1)
    years_to_ret = ret_age - plan.current_age
    retirement_years = life_exp - ret_age + 1  # ages ret_age..life_exp inclusive

    r = float(plan.expected_return_pct) / 100.0
    sigma = float(plan.return_volatility_pct) / 100.0
    inf = float(plan.inflation_pct) / 100.0
    swr = float(plan.safe_withdrawal_pct) / 100.0

    annual_exp_today = float(plan.monthly_expense_today) * 12.0
    annual_contrib = float(plan.monthly_contribution) * 12.0
    annual_exp_at_ret = annual_exp_today * ((1.0 + inf) ** years_to_ret)
    fire_number = annual_exp_at_ret / swr if swr > 0 else 0.0
    mu = math.log1p(r) - 0.5 * sigma * sigma

    ages = list(range(plan.current_age, life_exp + 1))
    corpora_by_offset: list[list[float]] = [[] for _ in ages]
    corpus_at_retirement: list[float] = []
    years_lasts: list[int] = []

    rng = random.Random(int(seed))
    for _ in range(int(simulations)):
        corpus = float(plan.current_corpus)
        last_year = 0
        depleted = False
        for offset, age in enumerate(ages):
            corpora_by_offset[offset].append(corpus)
            if age == ret_age:
                corpus_at_retirement.append(corpus)

            if sigma <= 0:
                gross = 1.0 + r
            else:
                z = rng.gauss(0.0, 1.0)
                gross = math.exp(mu + sigma * z)

            if age < ret_age:
                corpus = corpus * gross + annual_contrib
            else:
                if not depleted and corpus > 0:
                    last_year += 1
                exp_nom = annual_exp_today * ((1.0 + inf) ** offset)
                corpus = corpus * gross - exp_nom
                if corpus <= 0:
                    corpus = 0.0
                    depleted = True

        years_lasts.append(last_year)

    today_year = date.today().year
    projection: list[MonteCarloPoint] = []
    for offset, age in enumerate(ages):
        values = sorted(corpora_by_offset[offset])
        exp_nom = annual_exp_today * ((1.0 + inf) ** offset)
        target_nom = exp_nom / swr if swr > 0 else 0.0
        phase = "accumulation" if age < ret_age else "retirement"
        projection.append(
            MonteCarloPoint(
                age=age,
                year=today_year + offset,
                phase=phase,
                p10=_money(percentile(values, 0.10)),
                p25=_money(percentile(values, 0.25)),
                p50=_money(percentile(values, 0.50)),
                p75=_money(percentile(values, 0.75)),
                p90=_money(percentile(values, 0.90)),
                fire_target=_money(target_nom),
                annual_contribution=_money(annual_contrib if phase == "accumulation" else 0.0),
                annual_expense_nominal=_money(exp_nom),
            )
        )

    sorted_ret = sorted(corpus_at_retirement)
    median_ret = percentile(sorted_ret, 0.50)
    p10_ret = percentile(sorted_ret, 0.10)
    p90_ret = percentile(sorted_ret, 0.90)
    success_count = sum(1 for y in years_lasts if y >= retirement_years)
    fire_reached_count = sum(1 for value in corpus_at_retirement if value >= fire_number)
    med_years = int(round(percentile(sorted(float(y) for y in years_lasts), 0.50)))

    assumptions_note = (
        f"{simulations:,} seeded simulations (seed {seed}) with annual log-normal returns "
        f"({float(plan.expected_return_pct):g}% expected return, {float(plan.return_volatility_pct):g}% volatility) "
        f"and {float(plan.inflation_pct):g}% inflation. Contributions and withdrawals are annual; "
        f"figures are nominal INR. Success means the corpus funds every retirement year through age {life_exp}. "
        "Projection only — not financial advice."
    )

    return MonteCarloResponse(
        plan=plan,
        simulations=simulations,
        seed=seed,
        years_to_retirement=years_to_ret,
        fire_number=_money(fire_number),
        success_probability_pct=round(success_count / simulations * 100.0, 2),
        median_corpus_at_retirement=_money(median_ret),
        p10_corpus_at_retirement=_money(p10_ret),
        p90_corpus_at_retirement=_money(p90_ret),
        probability_reaching_fire_target_pct=round(fire_reached_count / simulations * 100.0, 2),
        median_years_corpus_lasts=med_years,
        on_track_median=median_ret >= fire_number,
        projection=projection,
        assumptions_note=assumptions_note,
    )
