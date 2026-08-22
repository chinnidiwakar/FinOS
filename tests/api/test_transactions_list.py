"""
GET /v1/transactions is a raw ledger view (every txn_type, unlike spend
analytics) — with one exception: a positive cc_payment is the card-side
"payment received" acknowledgment, not a real transaction on its own. The
matching debit on the paying account already shows the real money movement,
so showing both read as money arriving twice. See CLAUDE.md 2026-06-25 entry.
"""

import hashlib
import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio

from api.models.holdings import Holding
from api.models.persons import Person
from api.models.transactions import Transaction, TxnType
from api.routes.v1.transactions import get_transactions

pytestmark = pytest.mark.asyncio


def _txn(*, account_id, person_id, txn_date, amount, txn_type, desc) -> Transaction:
    row_hash = hashlib.sha256(f"{account_id}|{txn_date}|{amount}|{desc}".encode()).hexdigest()
    return Transaction(
        id=uuid.uuid4(),
        account_id=account_id,
        person_id=person_id,
        txn_date=txn_date,
        amount=Decimal(amount),
        txn_type=txn_type,
        description_raw=desc,
        source_row_hash=row_hash,
        source="sms",
    )


@pytest_asyncio.fixture
async def person_with_cc(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    card = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="credit_card",
        nickname="Test Card", institution="Test Bank", currency="INR",
        is_asset=False, metadata_={"last4": "1234"},
    )
    db_session.add(card)
    await db_session.commit()
    return person, card


async def test_cc_payment_credit_leg_hidden(db_session, person_with_cc):
    person, card = person_with_cc
    today = date.today()
    db_session.add(_txn(
        account_id=card.id, person_id=person.id, txn_date=today,
        amount="500.00", txn_type=TxnType.cc_payment, desc="Payment received towards your card",
    ))
    await db_session.commit()

    result = await get_transactions(db=db_session, person_id=person.id, account_id=None, from_date=None, to_date=None, search=None, categories=None, needs_review=False, page=1, page_size=50)

    assert result.items == []
    assert result.total == 0


async def test_cc_payment_debit_leg_still_shown(db_session, person_with_cc):
    person, card = person_with_cc
    today = date.today()
    db_session.add(_txn(
        account_id=card.id, person_id=person.id, txn_date=today,
        amount="-500.00", txn_type=TxnType.cc_payment, desc="Paid towards card via UPI",
    ))
    await db_session.commit()

    result = await get_transactions(db=db_session, person_id=person.id, account_id=None, from_date=None, to_date=None, search=None, categories=None, needs_review=False, page=1, page_size=50)

    assert result.total == 1
    assert result.items[0].description_raw == "Paid towards card via UPI"


async def test_other_positive_amounts_still_shown(db_session, person_with_cc):
    person, card = person_with_cc
    today = date.today()
    db_session.add(_txn(
        account_id=card.id, person_id=person.id, txn_date=today,
        amount="1000.00", txn_type=TxnType.standard, desc="Salary credit",
    ))
    await db_session.commit()

    result = await get_transactions(db=db_session, person_id=person.id, account_id=None, from_date=None, to_date=None, search=None, categories=None, needs_review=False, page=1, page_size=50)

    assert result.total == 1
    assert result.items[0].description_raw == "Salary credit"


async def test_categories_filter_uses_effective_category(db_session, person_with_cc):
    person, card = person_with_cc
    today = date.today()
    groceries = _txn(
        account_id=card.id, person_id=person.id, txn_date=today,
        amount="-500.00", txn_type=TxnType.standard, desc="DMart purchase",
    )
    groceries.category = "Groceries"
    fuel = _txn(
        account_id=card.id, person_id=person.id, txn_date=today,
        amount="-200.00", txn_type=TxnType.standard, desc="Shell fuel",
    )
    fuel.category = "Auto-tagged Fuel"
    fuel.user_category = "Fuel"  # user override should be what's matched, not the auto category
    other = _txn(
        account_id=card.id, person_id=person.id, txn_date=today,
        amount="-999.00", txn_type=TxnType.standard, desc="Random purchase",
    )
    other.category = "Shopping"
    db_session.add_all([groceries, fuel, other])
    await db_session.commit()

    result = await get_transactions(
        db=db_session, person_id=person.id, account_id=None, from_date=None, to_date=None,
        search=None, categories=["Groceries", "Fuel"], needs_review=False, page=1, page_size=50,
    )

    assert result.total == 2
    descs = {t.description_raw for t in result.items}
    assert descs == {"DMart purchase", "Shell fuel"}
