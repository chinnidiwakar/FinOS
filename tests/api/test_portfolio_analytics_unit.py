"""Pure math helpers for valuation-first portfolio analytics."""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from api.schemas.portfolio_analytics import TargetInput
from api.services.portfolio_analytics import (
    annualized_volatility,
    bucket_for_holding,
    chain_index,
    compute_drift_and_rebalance,
    max_drawdown,
    sharpe_ratio,
    sortino_ratio,
    twr_pct,
    validate_targets,
    xirr,
)


def test_chain_index_and_twr():
    assert chain_index([]) == []
    assert chain_index([100.0, 120.0, 90.0]) == [100.0, 120.0, 90.0]
    assert chain_index([200.0, 300.0]) == [100.0, 150.0]
    assert chain_index([0.0, 5.0]) == [100.0, 100.0]
    assert twr_pct([100.0, 120.0]) == 20.0
    assert twr_pct([100.0]) is None


def test_risk_metrics_and_drawdown():
    rets = [0.01, -0.02, 0.015, 0.0, -0.01, 0.02, 0.01, -0.005]
    vol = annualized_volatility(rets)
    assert vol is not None and vol > 0
    assert annualized_volatility([0.01]) is None
    assert sharpe_ratio(rets) is not None
    assert sortino_ratio(rets) is not None
    assert sharpe_ratio([0.0, 0.0, 0.0]) is None
    assert sortino_ratio([0.01, 0.02]) is None

    dd = max_drawdown([100.0, 120.0, 90.0, 150.0])
    assert dd == (25.0, 1, 2)
    assert max_drawdown([]) is None
    assert max_drawdown([100.0, 101.0])[0] == 0.0


def test_xirr_known_cashflows():
    rate = xirr([(date(2020, 1, 1), Decimal("-1000")), (date(2021, 1, 1), Decimal("1100"))])
    assert rate is not None
    assert abs(rate - 10.0) < 0.2
    # Loss case: pay 1000, get back 900 after a year.
    loss = xirr([(date(2020, 1, 1), Decimal("-1000")), (date(2021, 1, 1), Decimal("900"))])
    assert loss is not None and abs(loss + 10.0) < 0.2
    # No sign change → None.
    assert xirr([(date(2020, 1, 1), Decimal("100")), (date(2021, 1, 1), Decimal("200"))]) is None
    assert xirr([(date(2020, 1, 1), Decimal("-100"))]) is None


def test_bucket_mapping():
    assert bucket_for_holding(SimpleNamespace(holding_type="stock")) == "equity"
    assert bucket_for_holding(SimpleNamespace(holding_type="mutual_fund")) == "equity"
    assert bucket_for_holding(SimpleNamespace(holding_type="nps")) == "debt"
    assert bucket_for_holding(SimpleNamespace(holding_type="gold")) == "gold"
    assert bucket_for_holding(SimpleNamespace(holding_type="crypto")) == "crypto"
    assert bucket_for_holding(SimpleNamespace(holding_type="savings_account")) == "cash"
    assert bucket_for_holding(SimpleNamespace(holding_type="property")) == "other"


def test_drift_rebalance_and_target_validation():
    current = {
        "equity": Decimal("60000"),
        "debt": Decimal("40000"),
    }
    buckets, plan = compute_drift_and_rebalance(
        current, {"equity": 50.0, "debt": 50.0}
    )
    by_bucket = {b.bucket: b for b in buckets}
    assert by_bucket["equity"].current_pct == 60.0
    assert by_bucket["equity"].drift_pp == 10.0
    assert by_bucket["equity"].status == "over"
    assert by_bucket["debt"].status == "under"
    actions = {p.bucket: p for p in plan}
    assert actions["equity"].action == "sell"
    assert actions["equity"].amount_inr == Decimal("10000.00")
    assert actions["debt"].action == "buy"
    assert actions["debt"].amount_inr == Decimal("10000.00")

    # On-track bucket within ±5pp.
    buckets2, plan2 = compute_drift_and_rebalance(
        {"equity": Decimal("50000"), "debt": Decimal("50000")},
        {"equity": 52.0, "debt": 48.0},
    )
    assert {b.bucket: b.status for b in buckets2} == {"debt": "on_track", "equity": "on_track"}
    assert all(p.action == "hold" for p in plan2)

    chosen = validate_targets(
        [TargetInput(bucket="equity", target_pct=60), TargetInput(bucket="debt", target_pct=40)]
    )
    assert len(chosen) == 2
    assert validate_targets([]) == []
    with pytest.raises(ValueError):
        validate_targets([TargetInput(bucket="equity", target_pct=50)])
    with pytest.raises(ValueError):
        validate_targets([TargetInput(bucket="bogus", target_pct=100)])
    with pytest.raises(ValueError):
        validate_targets(
            [TargetInput(bucket="equity", target_pct=120), TargetInput(bucket="debt", target_pct=-20)]
        )
