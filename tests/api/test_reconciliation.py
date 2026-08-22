"""
/v1/reconciliation/summary — bridges Net Savings against real bank-balance
change for a date range (see docs/ctx/reconciliation.md). Built after a
manual reconciliation session found several real gaps (mis-categorized
transfers hiding real spend, an untracked account, a broken parser) — this
endpoint automates the same bridge-formula check going forward.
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
from api.repos.holdings import upsert_holding_valuation
from api.routes.v1.reconciliation import get_reconciliation_summary

pytestmark = pytest.mark.asyncio

FROM = date(2025, 4, 1)
TO = date(2026, 3, 31)


def _txn(*, account_id, person_id, txn_date, amount, txn_type, desc) -> Transaction:
    row_hash = hashlib.sha256(
        f"{account_id}|{txn_date}|{amount}|{desc}|{uuid.uuid4()}".encode()
    ).hexdigest()
    return Transaction(
        id=uuid.uuid4(), account_id=account_id, person_id=person_id,
        txn_date=txn_date, amount=Decimal(amount), txn_type=txn_type,
        description_raw=desc, source_row_hash=row_hash, source="statement",
    )


@pytest_asyncio.fixture
async def setup(db_session):
    # Single savings account + one credit card.  Tests that need a second
    # savings account (the suspicious-transfer tests) use `second_account`.
    # Keeping this minimal prevents an unused second holding from silently
    # making every bridge test "partial" due to missing closing balance.
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    holding_a = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Bank A", institution="Test Bank", currency="INR", is_asset=True,
    )
    card = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="credit_card",
        nickname="Test Card", institution="Test Bank", currency="INR", is_asset=False,
    )
    db_session.add_all([holding_a, card])
    await db_session.commit()
    return person, holding_a, card


@pytest_asyncio.fixture
async def second_account(db_session, setup):
    person, _a, _card = setup
    holding_b = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Bank B", institution="Test Bank", currency="INR", is_asset=True,
    )
    db_session.add(holding_b)
    await db_session.commit()
    return holding_b


# ── Bridge formula tests ──────────────────────────────────────────────────────

async def test_perfectly_reconciled_period(db_session, setup):
    person, a, _card = setup
    await upsert_holding_valuation(db_session, a.id, FROM, Decimal("1000"))
    await upsert_holding_valuation(db_session, a.id, TO, Decimal("1200"))
    db_session.add_all([
        _txn(account_id=a.id, person_id=person.id, txn_date=date(2025, 5, 1),
             amount="500.00", txn_type=TxnType.standard, desc="income"),
        _txn(account_id=a.id, person_id=person.id, txn_date=date(2025, 6, 1),
             amount="-300.00", txn_type=TxnType.standard, desc="spend"),
    ])
    await db_session.commit()

    s = await get_reconciliation_summary(db=db_session, person_id=person.id, from_=FROM, to=TO)

    assert s.net_savings == Decimal("200.00")
    assert s.expected_delta_cash == Decimal("200.00")
    assert s.actual_delta_cash == Decimal("200.00")
    assert s.is_partial is False
    assert s.residual == Decimal("0.00")


async def test_investment_outflow_subtracted_from_expected(db_session, setup):
    # Net savings alone overstates retained cash when money leaves to investments.
    person, a, _card = setup
    await upsert_holding_valuation(db_session, a.id, FROM, Decimal("1000"))
    await upsert_holding_valuation(db_session, a.id, TO, Decimal("1100"))
    db_session.add_all([
        _txn(account_id=a.id, person_id=person.id, txn_date=date(2025, 5, 1),
             amount="500.00", txn_type=TxnType.standard, desc="income"),
        _txn(account_id=a.id, person_id=person.id, txn_date=date(2025, 6, 1),
             amount="-300.00", txn_type=TxnType.standard, desc="spend"),
        _txn(account_id=a.id, person_id=person.id, txn_date=date(2025, 7, 1),
             amount="-100.00", txn_type=TxnType.investment, desc="SIP"),
    ])
    await db_session.commit()

    s = await get_reconciliation_summary(db=db_session, person_id=person.id, from_=FROM, to=TO)

    assert s.net_savings == Decimal("200.00")        # investment excluded from spend
    assert s.investment_outflow == Decimal("100.00")
    assert s.expected_delta_cash == Decimal("100.00")
    assert s.actual_delta_cash == Decimal("100.00")
    assert s.residual == Decimal("0.00")


async def test_cc_payment_bank_debit_counted_not_card_ack(db_session, setup):
    # The bank-side debit (amount<0) reduces expected cash — the card-side
    # positive acknowledgment leg (amount>0) is bookkeeping, not money leaving.
    person, a, card = setup
    await upsert_holding_valuation(db_session, a.id, FROM, Decimal("1000"))
    await upsert_holding_valuation(db_session, a.id, TO, Decimal("950"))
    db_session.add_all([
        _txn(account_id=a.id, person_id=person.id, txn_date=date(2025, 5, 1),
             amount="-50.00", txn_type=TxnType.cc_payment, desc="bill debit"),
        _txn(account_id=card.id, person_id=person.id, txn_date=date(2025, 5, 1),
             amount="50.00", txn_type=TxnType.cc_payment, desc="ack leg on card"),
    ])
    await db_session.commit()

    s = await get_reconciliation_summary(db=db_session, person_id=person.id, from_=FROM, to=TO)

    assert s.cc_payment_outflow == Decimal("50.00")
    assert s.expected_delta_cash == Decimal("-50.00")
    assert s.actual_delta_cash == Decimal("-50.00")
    assert s.residual == Decimal("0.00")
    # credit card is a liability — must not appear in accounts list
    assert all(acc.nickname != "Test Card" for acc in s.accounts)


# ── Data quality flags ────────────────────────────────────────────────────────

async def test_no_valuations_at_all_is_missing(db_session, setup):
    # When NO valuation exists for a holding — not even a stale one — both
    # boundaries are "missing" and the whole summary is partial.
    person, _a, _card = setup  # no upsert_holding_valuation calls
    await db_session.commit()

    s = await get_reconciliation_summary(db=db_session, person_id=person.id, from_=FROM, to=TO)

    acct = next(acc for acc in s.accounts if acc.nickname == "Bank A")
    assert acct.opening_quality == "missing"
    assert acct.closing_quality == "missing"
    assert acct.delta is None
    assert s.is_partial is True
    assert s.actual_delta_cash is None
    assert s.residual is None


async def test_stale_closing_balance_marks_partial(db_session, setup):
    # A snapshot that exists but is far from the closing date → stale,
    # not usable for a reliable delta.
    person, a, _card = setup
    await upsert_holding_valuation(db_session, a.id, FROM, Decimal("1000"))
    await upsert_holding_valuation(db_session, a.id, TO - timedelta(days=60), Decimal("1100"))
    await db_session.commit()

    s = await get_reconciliation_summary(db=db_session, person_id=person.id, from_=FROM, to=TO)

    acct = next(acc for acc in s.accounts if acc.nickname == "Bank A")
    assert acct.opening_quality == "verified"
    assert acct.closing_quality == "stale"
    assert acct.delta is None
    assert s.is_partial is True


# ── Suspicious transfer detection ─────────────────────────────────────────────

async def test_transfer_with_no_matching_leg_is_flagged(db_session, setup):
    person, a, _card = setup
    db_session.add(_txn(
        account_id=a.id, person_id=person.id, txn_date=date(2025, 5, 1),
        amount="-1000.00", txn_type=TxnType.transfer, desc="orphan transfer",
    ))
    await db_session.commit()

    s = await get_reconciliation_summary(db=db_session, person_id=person.id, from_=FROM, to=TO)

    assert len(s.suspicious_transfers) == 1
    assert s.suspicious_transfers[0].description_raw == "orphan transfer"


async def test_transfer_with_opposite_leg_on_other_holding_not_flagged(
    db_session, setup, second_account
):
    # The matching leg may be any txn_type (e.g. 'standard'), matching the
    # real-world pattern where the receiving account's categorizer never fired
    # a transfer rule — this was the actual bug found: Kotak's inbound leg
    # from Axis defaulted to 'standard', so the match must look beyond 'transfer'.
    person, a, _card = setup
    b = second_account
    db_session.add_all([
        _txn(account_id=a.id, person_id=person.id, txn_date=date(2025, 5, 1),
             amount="-1000.00", txn_type=TxnType.transfer, desc="self transfer out"),
        _txn(account_id=b.id, person_id=person.id, txn_date=date(2025, 5, 2),
             amount="1000.00", txn_type=TxnType.standard, desc="self transfer in"),
    ])
    await db_session.commit()

    s = await get_reconciliation_summary(db=db_session, person_id=person.id, from_=FROM, to=TO)

    assert s.suspicious_transfers == []


async def test_same_account_opposite_txn_does_not_clear_flag(db_session, setup):
    # A same-account opposite transaction must NOT satisfy the match — the
    # money must reach a DIFFERENT one of the person's holdings.
    person, a, _card = setup
    db_session.add_all([
        _txn(account_id=a.id, person_id=person.id, txn_date=date(2025, 5, 1),
             amount="-1000.00", txn_type=TxnType.transfer, desc="transfer out"),
        _txn(account_id=a.id, person_id=person.id, txn_date=date(2025, 5, 1),
             amount="1000.00", txn_type=TxnType.standard, desc="same-account credit"),
    ])
    await db_session.commit()

    s = await get_reconciliation_summary(db=db_session, person_id=person.id, from_=FROM, to=TO)

    assert len(s.suspicious_transfers) == 1
