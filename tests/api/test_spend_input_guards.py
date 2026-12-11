"""
Input-validation + scoping guards for the spend/ledger endpoints.

Covers four defects found in the 2026-12 audit:
  1. A malformed `month` reached int()/date() and surfaced as a 500.
  2. An unknown `txn_type_filter` silently fell through to "no filter",
     returning the whole month's outflows under a drill-down label.
  3. A search term containing % or _ was treated as a LIKE wildcard.
  4. confirm-all could auto-confirm "not my money" (nature-tagged) rows.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from fastapi import HTTPException

from api.models.holdings import Holding
from api.models.persons import Person
from api.models.transactions import MoneyNature, Transaction, TxnType
from api.routes.v1.spend import (
    confirm_all,
    get_spend_summary,
    get_spend_transactions,
)


@pytest_asyncio.fixture
async def account(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    holding = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Test Savings", institution="Axis", currency="INR",
        is_asset=True, metadata_={"account_number": "123"},
    )
    db_session.add(holding)
    await db_session.commit()
    return person, holding


def _txn(person, holding, **kw):
    base = dict(
        id=uuid.uuid4(), account_id=holding.id, person_id=person.id,
        txn_date=date(2026, 4, 5), amount=Decimal("-100.00"),
        description_raw="x", txn_type=TxnType.standard,
        source="statement", source_row_hash=str(uuid.uuid4()),
    )
    base.update(kw)
    return Transaction(**base)


# ── 1. month validation ───────────────────────────────────────────────────────

@pytest.mark.parametrize("bad", ["2026-13", "2026-00", "26-04", "2026/04", "", "abcd-ef"])
@pytest.mark.asyncio
async def test_bad_month_is_422_not_500(db_session, account, bad):
    person, _ = account
    with pytest.raises(HTTPException) as exc:
        await get_spend_summary(db_session, person.id, bad)
    assert exc.value.status_code == 422


@pytest.mark.asyncio
async def test_valid_month_still_works(db_session, account):
    person, _ = account
    summary = await get_spend_summary(db_session, person.id, "2026-04")
    assert summary.month == "2026-04"


# ── 2. txn_type_filter validation ─────────────────────────────────────────────

@pytest.mark.asyncio
async def test_unknown_txn_type_filter_is_422(db_session, account):
    person, _ = account
    with pytest.raises(HTTPException) as exc:
        await get_spend_transactions(
            db_session, person.id, month="2026-04", category=None, review=False,
            sort="date", txn_type_filter="bogus", page=1, page_size=50,
        )
    assert exc.value.status_code == 422


@pytest.mark.asyncio
async def test_expense_txn_type_filter_still_works(db_session, account):
    person, holding = account
    db_session.add(_txn(person, holding, amount=Decimal("-100.00")))
    await db_session.commit()
    page = await get_spend_transactions(
        db_session, person.id, month="2026-04", category=None, review=False,
        sort="date", txn_type_filter="expense", page=1, page_size=50,
    )
    assert page.total == 1


# ── 3. LIKE wildcard escaping ─────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_search_percent_is_literal(db_session, account):
    person, holding = account
    db_session.add_all([
        _txn(person, holding, description_raw="CASHBACK 50% OFF"),
        _txn(person, holding, description_raw="ORDINARY PURCHASE"),
    ])
    await db_session.commit()

    from api.routes.v1.transactions import get_transactions

    page = await get_transactions(
        db_session, person.id, txn_id=None, account_id=None, from_date=None,
        to_date=None, search="50%", categories=None, needs_review=False,
        page=1, page_size=50,
    )
    # Without escaping, "%" matched everything (2 rows); now only the literal one.
    assert page.total == 1
    assert page.items[0].description_raw == "CASHBACK 50% OFF"


# ── 4. confirm-all must skip "not my money" rows ──────────────────────────────

@pytest.mark.asyncio
async def test_confirm_all_skips_nature_tagged_rows(db_session, account):
    person, holding = account
    db_session.add_all([
        _txn(person, holding, description_raw="normal", category="Shopping"),
        _txn(
            person, holding, description_raw="friend's money",
            category="Shopping", nature=MoneyNature.custody.value,
        ),
    ])
    await db_session.commit()

    res = await confirm_all(db_session, person.id, month="2026-04")
    assert res["confirmed"] == 1
