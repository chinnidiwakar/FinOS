"""
Dashboard's "Recent Transactions" / "Total imported" must show every txn_type,
same philosophy as the /v1/transactions ledger — only spend analytics
(monthly_spend) should exclude transfer/cc_payment/investment.

Found via a real prod report: today's two CC bill payments (a debit + matching
credit pair, both txn_type='cc_payment') were invisible on the dashboard even
though they were real same-day activity, because get_summary() reused the
spend-analytics exclusion list for the recent-activity feed too.
"""

import hashlib
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
import pytest_asyncio

from api.models.holdings import Holding
from api.models.persons import Person
from api.models.transactions import Transaction, TxnType
from api.routes.v1.dashboard import get_summary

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


async def test_cc_payment_appears_in_recent_transactions(db_session, person_with_cc):
    person, card = person_with_cc
    today = date.today()
    db_session.add(_txn(
        account_id=card.id, person_id=person.id, txn_date=today,
        amount="-500.00", txn_type=TxnType.cc_payment, desc="CC bill payment debit",
    ))
    await db_session.commit()

    summary = await get_summary(db=db_session, person_id=person.id)

    assert any(t.description_raw == "CC bill payment debit" for t in summary.recent_transactions)
    assert summary.total_transactions == 1


async def test_cc_payment_credit_leg_hidden_from_recent_transactions(db_session, person_with_cc):
    # A positive cc_payment is the card-side "payment received" acknowledgment,
    # not a real transaction on its own — the matching debit (above) already
    # shows the real money movement. Showing both reads as money arriving twice.
    person, card = person_with_cc
    today = date.today()
    db_session.add(_txn(
        account_id=card.id, person_id=person.id, txn_date=today,
        amount="500.00", txn_type=TxnType.cc_payment, desc="Payment received towards your card",
    ))
    await db_session.commit()

    summary = await get_summary(db=db_session, person_id=person.id)

    assert summary.recent_transactions == []
    assert summary.total_transactions == 0


async def test_transfer_appears_in_recent_transactions(db_session, person_with_cc):
    person, card = person_with_cc
    today = date.today()
    db_session.add(_txn(
        account_id=card.id, person_id=person.id, txn_date=today,
        amount="-1000.00", txn_type=TxnType.transfer, desc="Internal transfer",
    ))
    await db_session.commit()

    summary = await get_summary(db=db_session, person_id=person.id)

    assert any(t.description_raw == "Internal transfer" for t in summary.recent_transactions)


async def test_cc_payment_still_excluded_from_monthly_spend(db_session, person_with_cc):
    person, card = person_with_cc
    today = date.today()
    db_session.add(_txn(
        account_id=card.id, person_id=person.id, txn_date=today,
        amount="-500.00", txn_type=TxnType.cc_payment, desc="CC bill payment debit",
    ))
    db_session.add(_txn(
        account_id=card.id, person_id=person.id, txn_date=today,
        amount="-200.00", txn_type=TxnType.standard, desc="Real purchase",
    ))
    await db_session.commit()

    summary = await get_summary(db=db_session, person_id=person.id)

    month_key = today.strftime("%Y-%m")
    this_month = next((m for m in summary.monthly_spend if m.month == month_key), None)
    assert this_month is not None
    assert this_month.total == Decimal("200.00")  # only the standard purchase, not the cc_payment


async def test_monthly_cashflow_income_and_spend(db_session, person_with_cc):
    # monthly_spend now carries income too: credits on non-excluded types count,
    # transfers/investments/cc_payments don't (same exclusions as /v1/spend).
    person, card = person_with_cc
    today = date.today()
    db_session.add(_txn(
        account_id=card.id, person_id=person.id, txn_date=today,
        amount="-300.00", txn_type=TxnType.standard, desc="Groceries",
    ))
    db_session.add(_txn(
        account_id=card.id, person_id=person.id, txn_date=today,
        amount="50000.00", txn_type=TxnType.standard, desc="Salary credit",
    ))
    db_session.add(_txn(
        account_id=card.id, person_id=person.id, txn_date=today,
        amount="9999.00", txn_type=TxnType.transfer, desc="Self transfer in",
    ))
    await db_session.commit()

    summary = await get_summary(db=db_session, person_id=person.id)

    month_key = today.strftime("%Y-%m")
    this_month = next((m for m in summary.monthly_spend if m.month == month_key), None)
    assert this_month is not None
    assert this_month.total == Decimal("300.00")
    assert this_month.income == Decimal("50000.00")  # transfer credit excluded
    assert this_month.txn_count == 1                 # spend rows only


async def test_income_only_month_appears_with_zero_spend(db_session, person_with_cc):
    person, card = person_with_cc
    today = date.today()
    db_session.add(_txn(
        account_id=card.id, person_id=person.id, txn_date=today,
        amount="1000.00", txn_type=TxnType.standard, desc="Refund credit",
    ))
    await db_session.commit()

    summary = await get_summary(db=db_session, person_id=person.id)

    month_key = today.strftime("%Y-%m")
    this_month = next((m for m in summary.monthly_spend if m.month == month_key), None)
    assert this_month is not None
    assert this_month.total == Decimal("0")
    assert this_month.income == Decimal("1000.00")


async def test_recent_transactions_ordered_by_date_then_created_at(db_session, person_with_cc):
    person, card = person_with_cc
    older = date.today() - timedelta(days=5)
    newer = date.today()
    db_session.add(_txn(
        account_id=card.id, person_id=person.id, txn_date=older,
        amount="-10.00", txn_type=TxnType.standard, desc="Older txn",
    ))
    db_session.add(_txn(
        account_id=card.id, person_id=person.id, txn_date=newer,
        amount="-20.00", txn_type=TxnType.standard, desc="Newer txn",
    ))
    await db_session.commit()

    summary = await get_summary(db=db_session, person_id=person.id)

    assert summary.recent_transactions[0].description_raw == "Newer txn"
