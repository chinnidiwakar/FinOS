"""Reports — spending vs normal trailing-baseline comparison."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from api.models.holdings import Holding
from api.models.persons import Person
from api.models.transactions import Transaction, TxnType
from api.routes.v1.reports import get_spending_vs_normal
from api.services.reports import (
    direction_for,
    parse_month,
    pct_delta,
    shift_month_key,
    spending_vs_normal,
)


def test_month_helpers():
    assert parse_month("2026-04") == (date(2026, 4, 1), date(2026, 4, 30))
    assert parse_month("2026-02") == (date(2026, 2, 1), date(2026, 2, 28))
    with pytest.raises(ValueError):
        parse_month("2026-13")
    with pytest.raises(ValueError):
        parse_month("2026-4")
    assert shift_month_key("2026-01", -1) == "2025-12"
    assert shift_month_key("2026-12", 1) == "2027-01"
    assert pct_delta(Decimal("150"), Decimal("100")) == 50.0
    assert pct_delta(Decimal("50"), Decimal("100")) == -50.0
    assert pct_delta(Decimal("50"), Decimal("0")) is None
    assert direction_for(None) == "flat"
    assert direction_for(0.2) == "flat"
    assert direction_for(5.0) == "up"
    assert direction_for(-6.0) == "down"


def _txn(person, holding, **kw):
    base = dict(
        id=uuid.uuid4(), account_id=holding.id, person_id=person.id,
        txn_date=date(2026, 12, 5), amount=Decimal("-100.00"),
        description_raw="x", txn_type=TxnType.standard,
        source="statement", source_row_hash=str(uuid.uuid4()),
    )
    base.update(kw)
    return Transaction(**base)


async def _person_account(db_session):
    person = Person(id=uuid.uuid4(), name="Reports Tester")
    db_session.add(person)
    holding = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Test Savings", institution="Axis", currency="INR",
        is_asset=True, metadata_={"account_number": "123"},
    )
    db_session.add(holding)
    await db_session.commit()
    return person, holding


async def test_spending_vs_normal_uses_trailing_months_and_refund_math(db_session):
    person, holding = await _person_account(db_session)
    db_session.add_all([
        # Current month (2027-01)
        _txn(person, holding, txn_date=date(2027, 1, 4), amount=Decimal("-1500"), category="Shopping"),
        _txn(person, holding, txn_date=date(2027, 1, 6), amount=Decimal("-300"), category="EMI"),
        # Prior month (2026-12): Shopping net 1000 - 200 = 800
        _txn(person, holding, txn_date=date(2026, 12, 3), amount=Decimal("-1000"), category="Shopping"),
        _txn(person, holding, txn_date=date(2026, 12, 8), amount=Decimal("200"),
             txn_type=TxnType.refund, category="Shopping"),
        # Window month (2026-11)
        _txn(person, holding, txn_date=date(2026, 11, 9), amount=Decimal("-600"), category="Shopping"),
        # Excluded from spend
        _txn(person, holding, txn_date=date(2027, 1, 6), amount=Decimal("-25000"),
             txn_type=TxnType.transfer, category="Transfer"),
        _txn(person, holding, txn_date=date(2027, 1, 6), amount=Decimal("-5000"),
             txn_type=TxnType.investment, category="Investments"),
    ])
    await db_session.commit()

    result = await spending_vs_normal(db_session, person.id, "2027-01", window=2)

    assert result.current_total == Decimal("1800")
    assert result.prior_total == Decimal("800")
    assert result.normal_months == ["2026-12", "2026-11"]
    assert result.normal_total == Decimal("700.00")

    by_cat = {c.category: c for c in result.categories}
    shopping = by_cat["Shopping"]
    assert shopping.current == Decimal("1500")
    assert shopping.prior == Decimal("800")
    assert shopping.normal == Decimal("700.00")
    assert shopping.delta_vs_prior_pct == 87.5
    assert shopping.delta_vs_normal_pct == 114.3
    assert shopping.direction == "up"

    emi = by_cat["EMI"]
    assert emi.current == Decimal("300")
    assert emi.normal == Decimal("0.00")
    assert emi.delta_vs_normal_pct is None
    assert emi.direction == "flat"

    assert "2026-12, 2026-11" in (result.coverage_note or "")


async def test_spending_vs_normal_no_history_and_insufficient_window(db_session):
    person, holding = await _person_account(db_session)
    db_session.add(
        _txn(person, holding, txn_date=date(2027, 1, 2), amount=Decimal("-100"), category="Dining")
    )
    await db_session.commit()

    result = await spending_vs_normal(db_session, person.id, "2027-01", window=3)
    assert result.current_total == Decimal("100")
    assert result.prior_total == Decimal("0")
    assert result.normal_total == Decimal("0")
    assert result.normal_months == []
    assert result.coverage_note.startswith("No prior months")

    # One prior month only: coverage note names the shortfall.
    db_session.add(
        _txn(person, holding, txn_date=date(2026, 12, 2), amount=Decimal("-100"), category="Dining")
    )
    await db_session.commit()
    result = await spending_vs_normal(db_session, person.id, "2027-01", window=3)
    assert result.normal_months == ["2026-12"]
    assert result.normal_total == Decimal("100.00")
    assert "Only 1 of 3 window months" in (result.coverage_note or "")


async def test_spending_vs_normal_refund_does_not_offset_other_category(db_session):
    person, holding = await _person_account(db_session)
    db_session.add_all([
        _txn(person, holding, txn_date=date(2027, 1, 3), amount=Decimal("-500"), category="Groceries"),
        _txn(person, holding, txn_date=date(2027, 1, 4), amount=Decimal("900"),
             txn_type=TxnType.refund, category="Refund"),
    ])
    await db_session.commit()

    result = await spending_vs_normal(db_session, person.id, "2027-01", window=3)
    by_cat = {c.category: c for c in result.categories}
    assert by_cat["Groceries"].current == Decimal("500")
    assert by_cat["Refund"].current == Decimal("0")
    assert result.current_total == Decimal("500")


async def test_spending_vs_normal_rejects_bad_month(db_session):
    person, _ = await _person_account(db_session)
    with pytest.raises(HTTPException) as exc:
        await get_spending_vs_normal(db_session, person.id, month="2026-13", window=3)
    assert exc.value.status_code == 422


async def test_spending_vs_normal_sql_query_matches_route_model(db_session):
    person, holding = await _person_account(db_session)
    db_session.add(
        _txn(person, holding, txn_date=date(2027, 1, 2), amount=Decimal("-42"), category="Food")
    )
    await db_session.commit()
    rows = (await db_session.execute(select(Transaction))).scalars().all()
    assert len(rows) == 1
    result = await get_spending_vs_normal(db_session, person.id, month="2027-01", window=3)
    assert result.categories[0].category == "Food"
