"""Portfolio analytics API: performance, X-ray, allocation and target updates."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from api.models.holdings import Holding, HoldingValuation
from api.models.persons import Person
from api.routes.v1.portfolio_analytics import (
    portfolio_allocation,
    portfolio_performance,
    portfolio_targets,
    portfolio_xray,
)
from api.schemas.portfolio_analytics import TargetInput, TargetsUpdate


async def _portfolio(db_session):
    person = Person(id=uuid.uuid4(), name="Analytics Tester")
    db_session.add(person)
    stock = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="stock", nickname="Broker Stocks",
        institution="Groww", currency="INR", is_asset=True,
        metadata_={"invested_value": "1000"},
    )
    gold = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="gold", nickname="Digital Gold",
        institution="Groww", currency="INR", is_asset=True,
        metadata_={
            "invested_value": "1000",
            "purchases": [{"date": "2026-01-01", "total_cost_inr": "1000"}],
        },
    )
    db_session.add_all([stock, gold])
    db_session.add_all([
        HoldingValuation(id=uuid.uuid4(), holding_id=stock.id, as_of_date=date(2026, 1, 1), value=Decimal("1000"), source="manual"),
        HoldingValuation(id=uuid.uuid4(), holding_id=gold.id, as_of_date=date(2026, 1, 1), value=Decimal("1000"), source="manual"),
        HoldingValuation(id=uuid.uuid4(), holding_id=stock.id, as_of_date=date(2026, 6, 1), value=Decimal("1200"), source="manual"),
        HoldingValuation(id=uuid.uuid4(), holding_id=stock.id, as_of_date=date(2027, 1, 1), value=Decimal("1500"), source="manual"),
        HoldingValuation(id=uuid.uuid4(), holding_id=gold.id, as_of_date=date(2027, 1, 1), value=Decimal("2000"), source="manual"),
    ])
    await db_session.commit()
    return person, stock, gold


async def test_performance_all_period_twr_xirr_and_coverage(db_session):
    person, stock, gold = await _portfolio(db_session)
    perf = await portfolio_performance(db_session, person.id, period="ALL")
    assert perf.period == "ALL"
    # Timeline: 2000 → 2200 → 3500
    assert [float(p.value) for p in perf.index_series] == [2000.0, 2200.0, 3500.0]
    assert [p.index for p in perf.index_series] == [100.0, 110.0, 175.0]
    assert perf.twr_pct == 75.0
    assert perf.risk.observations == 3
    assert perf.risk.max_drawdown_pct == 0.0
    assert perf.risk.volatility_pct is None  # not enough observations
    assert perf.coverage.snapshot_count == 3
    assert perf.coverage.snapshot_from == date(2026, 1, 1)

    by_id = {x.holding_id: x for x in perf.xirr}
    assert by_id[gold.id].basis == "gold_lots"
    assert by_id[gold.id].xirr_pct is not None
    assert by_id[stock.id].xirr_pct is None
    assert by_id[stock.id].reason == "needs purchase/sale cashflows"

    with pytest.raises(HTTPException) as exc:
        await portfolio_performance(db_session, person.id, period="BAD")
    assert exc.value.status_code == 422


async def test_xray_checks(db_session):
    person, _stock, gold = await _portfolio(db_session)
    result = await portfolio_xray(db_session, person.id)
    checks = {c.id: c for c in result.checks}
    assert set(checks) == {
        "concentration", "currency", "asset_class", "liquidity", "emergency_fund", "coverage",
    }
    # Gold is 2000 / 3500 = 57% → concentration risk.
    assert checks["concentration"].status == "risk"
    assert "57" in checks["concentration"].value
    assert checks["currency"].status == "ok"
    assert "non-INR" in checks["currency"].value
    assert checks["emergency_fund"].status == "ok"
    # Both holdings carry invested cost metadata.
    assert checks["coverage"].value.startswith("100%")
    # Gold bucket is 57% of the portfolio → below the 60% over-concentration bar.
    assert checks["asset_class"].status == "ok"
    assert "Gold" in checks["asset_class"].detail


async def test_allocation_targets_and_save_validation(db_session):
    person, _stock, _gold = await _portfolio(db_session)
    initial = await portfolio_allocation(db_session, person.id)
    assert initial.total_value == Decimal("3500")
    assert initial.targets_set is False
    by_bucket = {b.bucket: b for b in initial.buckets}
    assert by_bucket["equity"].current_value == Decimal("1500")
    assert by_bucket["gold"].current_value == Decimal("2000")
    assert by_bucket["equity"].status == "no_target"

    updated = await portfolio_targets(
        TargetsUpdate(targets=[
            TargetInput(bucket="equity", target_pct=60),
            TargetInput(bucket="gold", target_pct=40),
        ]),
        db_session, person.id,
    )
    assert updated.targets_set is True
    by_bucket = {b.bucket: b for b in updated.buckets}
    assert by_bucket["equity"].target_pct == 60.0
    assert by_bucket["equity"].status == "under"  # 42.86% vs 60
    assert by_bucket["gold"].status == "over"
    actions = {p.bucket: p for p in updated.rebalance_plan}
    assert actions["equity"].action == "buy"
    assert actions["gold"].action == "sell"
    assert actions["equity"].amount_inr == actions["gold"].amount_inr

    rows = (await db_session.execute(select(Holding).where(Holding.person_id == person.id))).scalars().all()
    assert len(rows) == 2

    with pytest.raises(HTTPException) as exc:
        await portfolio_targets(
            TargetsUpdate(targets=[TargetInput(bucket="equity", target_pct=50)]),
            db_session, person.id,
        )
    assert exc.value.status_code == 422

    # Bad sum keeps the previous target set intact.
    still = await portfolio_allocation(db_session, person.id)
    assert still.targets_set is True

    cleared = await portfolio_targets(TargetsUpdate(targets=[]), db_session, person.id)
    assert cleared.targets_set is False
