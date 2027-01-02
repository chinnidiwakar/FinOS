"""Reports Monte Carlo — retirement success simulation engine and endpoint."""

import uuid
from decimal import Decimal

import pytest
from pydantic import ValidationError

from api.routes.v1.reports import post_monte_carlo
from api.routes.v1.retirement import compute_retirement_projection
from api.schemas.monte_carlo import MonteCarloRequest
from api.schemas.retirement import RetirementPlanInput
from api.services.monte_carlo import percentile, simulate_retirement_monte_carlo


def _plan(**overrides) -> RetirementPlanInput:
    base = dict(
        current_age=30,
        retirement_age=55,
        life_expectancy=85,
        current_corpus=Decimal("2500000"),
        monthly_contribution=Decimal("30000"),
        monthly_expense_today=Decimal("50000"),
        expected_return_pct=Decimal("10"),
        return_volatility_pct=Decimal("12"),
        inflation_pct=Decimal("6"),
        safe_withdrawal_pct=Decimal("4"),
    )
    base.update(overrides)
    return RetirementPlanInput(**base)


def test_percentile_helper():
    values = [10.0, 20.0, 30.0, 40.0, 50.0]
    assert percentile([], 0.5) == 0.0
    assert percentile([42.0], 0.5) == 42.0
    assert percentile(values, 0.0) == 10.0
    assert percentile(values, 0.5) == 30.0
    assert percentile(values, 1.0) == 50.0
    assert percentile([0.0, 100.0], 0.1) == pytest.approx(10.0)


def test_seeded_simulation_is_reproducible():
    plan = _plan()
    first = simulate_retirement_monte_carlo(plan, simulations=400, seed=7)
    second = simulate_retirement_monte_carlo(plan, simulations=400, seed=7)
    other = simulate_retirement_monte_carlo(plan, simulations=400, seed=8)

    assert first == second
    assert first.seed == 7 and second.seed == 7
    assert other.seed == 8
    assert first.projection != other.projection


def test_zero_volatility_matches_deterministic_projection():
    plan = _plan(return_volatility_pct=Decimal("0"))
    deterministic = compute_retirement_projection(plan)
    simulation = simulate_retirement_monte_carlo(plan, simulations=100, seed=1)

    assert simulation.fire_number == deterministic.fire_number
    assert simulation.years_to_retirement == deterministic.years_to_retirement
    assert simulation.median_corpus_at_retirement == deterministic.projected_corpus_at_retirement
    assert simulation.p10_corpus_at_retirement == deterministic.projected_corpus_at_retirement
    assert simulation.p90_corpus_at_retirement == deterministic.projected_corpus_at_retirement
    assert simulation.median_years_corpus_lasts == deterministic.years_corpus_lasts
    assert simulation.on_track_median == deterministic.on_track
    assert simulation.success_probability_pct in (0.0, 100.0)
    assert len(simulation.projection) == len(deterministic.projection)

    for sim_point, det_point in zip(simulation.projection, deterministic.projection):
        assert sim_point.age == det_point.age
        assert sim_point.year == det_point.year
        assert sim_point.phase == det_point.phase
        assert sim_point.p10 == sim_point.p25 == sim_point.p50 == sim_point.p75 == sim_point.p90
        assert sim_point.p50 == det_point.corpus
        assert sim_point.fire_target == det_point.fire_target
        assert sim_point.annual_contribution == det_point.annual_contribution
        assert sim_point.annual_expense_nominal == det_point.annual_expense_nominal


def test_percentile_bands_are_ordered_and_widen_with_volatility():
    low_vol = simulate_retirement_monte_carlo(
        _plan(return_volatility_pct=Decimal("5")), simulations=600, seed=42
    )
    high_vol = simulate_retirement_monte_carlo(
        _plan(return_volatility_pct=Decimal("25")), simulations=600, seed=42
    )

    for result in (low_vol, high_vol):
        for point in result.projection:
            assert point.p10 <= point.p25 <= point.p50 <= point.p75 <= point.p90
        assert 0.0 <= result.success_probability_pct <= 100.0
        assert 0.0 <= result.probability_reaching_fire_target_pct <= 100.0

    ret_low = next(p for p in low_vol.projection if p.phase == "retirement")
    ret_high = next(p for p in high_vol.projection if p.phase == "retirement")
    low_spread = ret_low.p90 - ret_low.p10
    high_spread = ret_high.p90 - ret_high.p10
    assert high_spread > low_spread
    assert high_vol.success_probability_pct <= low_vol.success_probability_pct


def test_extreme_corpus_and_zero_corpus_outcomes():
    wealthy = simulate_retirement_monte_carlo(
        _plan(current_corpus=Decimal("1000000000000")), simulations=150, seed=3
    )
    assert wealthy.success_probability_pct == 100.0
    assert wealthy.probability_reaching_fire_target_pct == 100.0
    assert wealthy.on_track_median is True

    broke = simulate_retirement_monte_carlo(
        _plan(current_corpus=Decimal("0"), monthly_contribution=Decimal("0")),
        simulations=150,
        seed=3,
    )
    assert broke.success_probability_pct == 0.0
    assert broke.probability_reaching_fire_target_pct == 0.0
    assert broke.median_corpus_at_retirement == Decimal("0.00")
    assert broke.on_track_median is False
    assert broke.median_years_corpus_lasts == 0


def test_request_validation_bounds():
    plan = _plan()
    with pytest.raises(ValidationError):
        MonteCarloRequest(plan=plan, simulations=99)
    with pytest.raises(ValidationError):
        MonteCarloRequest(plan=plan, simulations=5001)
    with pytest.raises(ValidationError):
        MonteCarloRequest(plan=plan, seed=-1)
    with pytest.raises(ValidationError):
        RetirementPlanInput(return_volatility_pct=Decimal("41"))


async def test_monte_carlo_route_returns_response():
    body = MonteCarloRequest(plan=_plan(), simulations=200, seed=11)
    result = await post_monte_carlo(body, uuid.uuid4())

    assert result.simulations == 200
    assert result.seed == 11
    assert result.plan.return_volatility_pct == Decimal("12")
    assert result.success_probability_pct >= 0.0
    assert result.projection[0].age == 30
    assert result.projection[-1].age == 85
    assert "not financial advice" in result.assumptions_note.lower()


def test_default_plan_volatility():
    assert RetirementPlanInput().return_volatility_pct == Decimal("12.0")
