"""Sure tracking: unique holding types, INR FX, loan net-worth, insights, live prices."""

from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from api.repos.holdings import (
    ACCOUNT_TYPES,
    ALLOWED_HOLDING_TYPES,
    INVESTMENT_TYPES,
    LIABILITY_HOLDING_TYPES,
    MANUALLY_VALUED_TYPES,
    default_is_asset,
    validate_holding_type,
)
from api.services.fx import convert_to_inr
from api.services.insights import (
    InsightDraft,
    generate_insight_drafts,
)
from api.services.manual_prices import should_reprice_holding
from api.services.net_worth import inr_value_for_holding, unlinked_loan_liability


def test_unique_asset_and_debt_types_are_registered():
    for t in ("property", "vehicle", "crypto", "other_asset", "other_liability"):
        assert t in ALLOWED_HOLDING_TYPES
    assert "property" in ACCOUNT_TYPES
    assert "vehicle" in ACCOUNT_TYPES
    assert "other_asset" in ACCOUNT_TYPES
    assert "other_liability" in ACCOUNT_TYPES
    assert "other" in ACCOUNT_TYPES
    assert "crypto" in ACCOUNT_TYPES
    assert "crypto" in INVESTMENT_TYPES
    assert "property" in MANUALLY_VALUED_TYPES
    assert "other_liability" in LIABILITY_HOLDING_TYPES
    assert "credit_card" in LIABILITY_HOLDING_TYPES


def test_unknown_holding_type_is_rejected():
    with pytest.raises(HTTPException) as exc:
        validate_holding_type("spaceship")
    assert exc.value.status_code == 422
    validate_holding_type("property")
    validate_holding_type("other")


def test_default_is_asset_for_liability_types():
    assert default_is_asset("credit_card") is False
    assert default_is_asset("other_liability") is False
    assert default_is_asset("property") is True
    assert default_is_asset("savings_account") is True


def test_convert_to_inr_uses_rate_and_flags_missing():
    rates = {("USD", "INR"): Decimal("83.50")}
    converted, missing = convert_to_inr(Decimal("100"), "USD", rates)
    assert missing is False
    assert converted == Decimal("8350.00")

    same, missing_inr = convert_to_inr(Decimal("100"), "INR", rates)
    assert missing_inr is False
    assert same == Decimal("100")

    native, missing_eur = convert_to_inr(Decimal("50"), "EUR", rates)
    assert missing_eur is True
    assert native == Decimal("50")


def test_inr_value_for_holding_converts_non_inr_snapshot():
    holding = SimpleNamespace(currency="USD")
    rates = {("USD", "INR"): Decimal("80")}
    value, missing = inr_value_for_holding(holding, Decimal("10"), rates)
    assert missing is False
    assert value == Decimal("800")


def test_unlinked_loan_outstanding_counts_as_liability():
    loans = [
        SimpleNamespace(is_active=True, holding_id=None, outstanding_balance=Decimal("250000")),
        SimpleNamespace(is_active=True, holding_id=uuid4(), outstanding_balance=Decimal("100000")),
        SimpleNamespace(is_active=False, holding_id=None, outstanding_balance=Decimal("999")),
    ]
    assert unlinked_loan_liability(loans) == Decimal("250000")


def test_insight_drafts_cover_tracking_signals():
    drafts = generate_insight_drafts(
        month="2026-12",
        spend_this_month=Decimal("80000"),
        spend_last_month=Decimal("40000"),
        income_this_month=Decimal("50000"),
        cash_total=Decimal("400000"),
        monthly_spend_avg=Decimal("40000"),
        net_worth_now=Decimal("1200000"),
        net_worth_prev=Decimal("1000000"),
        savings_rate_now=Decimal("0.10"),
        savings_rate_prev=Decimal("0.30"),
        budgets_at_risk=[{"category": "Dining", "pct": 95}],
        bills_uncovered=[{"biller": "BESCOM", "amount": Decimal("2400")}],
        loan_payment_changes=[{"name": "Home loan", "old_emi": Decimal("20000"), "new_emi": Decimal("22000")}],
        review_count=3,
        due_bill_count=2,
        unknown_account_count=1,
    )
    types = {d.insight_type for d in drafts}
    assert "spending_anomaly" in types
    assert "cash_flow_warning" in types
    assert "idle_cash" in types
    assert "net_worth_milestone" in types
    assert "savings_rate_change" in types
    assert "budget_at_risk" in types
    assert "bill_not_covered" in types
    assert "loan_payment_change" in types
    assert "needs_review" in types
    assert "bills_due" in types
    assert "unmapped_accounts" in types
    assert all(isinstance(d, InsightDraft) for d in drafts)
    assert all(d.dedup_key for d in drafts)


def test_manual_reprice_skips_provider_owned_rows():
    manual_mf = SimpleNamespace(
        holding_type="mutual_fund",
        metadata_={"scheme_code": "120503", "units": 10, "source": "manual"},
    )
    owned_mf = SimpleNamespace(
        holding_type="mutual_fund",
        metadata_={"scheme_code": "120503", "units": 10, "sources": ["mfcentral"]},
    )
    manual_stock = SimpleNamespace(
        holding_type="stock",
        metadata_={"trading_symbol": "RELIANCE", "quantity": 5},
    )
    owned_stock = SimpleNamespace(
        holding_type="stock",
        metadata_={"trading_symbol": "RELIANCE", "quantity": 5, "sources": ["groww"]},
    )
    crypto = SimpleNamespace(
        holding_type="crypto",
        metadata_={"symbol": "BTC", "quantity": "0.25"},
    )
    gold = SimpleNamespace(holding_type="gold", metadata_={"quantity_grams": 10})

    assert should_reprice_holding(manual_mf) is True
    assert should_reprice_holding(owned_mf) is False
    assert should_reprice_holding(manual_stock) is True
    assert should_reprice_holding(owned_stock) is False
    assert should_reprice_holding(crypto) is True
    assert should_reprice_holding(gold) is False


def test_reprice_reads_orm_metadata_column_not_sqlalchemy_metadata():
    from api.models.holdings import Holding

    holding = Holding(
        holding_type="other",
        nickname="Misc",
        currency="INR",
        is_asset=True,
        metadata_={},
    )
    assert should_reprice_holding(holding) is False


def _insight_inputs(**overrides):
    base = dict(
        month="2026-12",
        spend_this_month=Decimal("80000"),
        spend_last_month=Decimal("40000"),
        income_this_month=Decimal("50000"),
        cash_total=Decimal("400000"),
        monthly_spend_avg=Decimal("40000"),
        net_worth_now=Decimal("1200000"),
        net_worth_prev=Decimal("1000000"),
        savings_rate_now=Decimal("0.10"),
        savings_rate_prev=Decimal("0.30"),
        budgets_at_risk=[{"category": "Dining", "pct": 95}],
        bills_uncovered=[{"biller": "BESCOM", "amount": Decimal("2400")}],
        loan_payment_changes=[{"name": "Home loan", "old_emi": Decimal("20000"), "new_emi": Decimal("22000")}],
        review_count=3,
        due_bill_count=2,
        unknown_account_count=1,
    )
    base.update(overrides)
    return base


@pytest.mark.asyncio
@pytest.mark.db
async def test_acknowledged_insight_stays_dismissed_until_signal_changes(db_session, monkeypatch):
    from api.models.persons import Person
    from api.services.insights import acknowledge_insight, refresh_insights_for_person

    person = Person(id=uuid4(), name="Tracker", email="tracker@example.com")
    db_session.add(person)
    await db_session.commit()

    inputs = _insight_inputs()

    async def fake_inputs(_db, _person_id):
        return dict(inputs)

    async def fake_history(**_kwargs):
        return []

    monkeypatch.setattr("api.services.insights.collect_insight_inputs", fake_inputs)
    monkeypatch.setattr("api.routes.v1.investments.get_net_worth_history", fake_history)

    first = await refresh_insights_for_person(db_session, person.id)
    assert first
    target = first[0]
    await acknowledge_insight(db_session, person.id, target.id)

    after_ack = await refresh_insights_for_person(db_session, person.id)
    assert all(row.id != target.id for row in after_ack)

    inputs["spend_this_month"] = Decimal("120000")
    resurfaced = await refresh_insights_for_person(db_session, person.id)
    assert any(row.dedup_key == target.dedup_key for row in resurfaced)
