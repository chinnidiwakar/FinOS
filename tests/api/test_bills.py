"""
Bills reminder engine tests:
  - reconcile_bills: cc_statement settled by a cc_payment; utility settled by a
    matching debit; non-matching txns leave the bill open.
  - materialize_recurring_bills: high-confidence monthly recurring → subscription bill.
  - derived display_status.
  - bill_digest: anomaly detection + LLM-skip handling.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import select

from api.models.bills import Bill
from api.models.holdings import Holding
from api.models.persons import Person
from api.models.transactions import Transaction, TxnType
from api.repos.bills import list_recent, mark_paid, upsert_bill
from api.services.categorization import LLMSkipped
from api.services.bills import (
    bill_digest,
    display_status,
    materialize_recurring_bills,
    reconcile_bills,
)

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def person_with_card(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    card = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="credit_card",
        nickname="Axis Neo", institution="Axis", currency="INR",
        is_asset=False, metadata_={"last4": "1234"},
    )
    db_session.add(card)
    await db_session.commit()
    return person, card


def _txn(person, holding, **kw):
    base = dict(
        id=uuid.uuid4(), account_id=holding.id, person_id=person.id,
        txn_date=date.today(), amount=Decimal("-500.00"),
        description_raw="x", txn_type=TxnType.standard,
        source="statement", source_row_hash=str(uuid.uuid4()),
    )
    base.update(kw)
    return Transaction(**base)


# ── Reconciliation ────────────────────────────────────────────────────────────

async def test_cc_statement_reconciled_by_payment(db_session, person_with_card):
    person, card = person_with_card
    due = date.today() + timedelta(days=3)
    await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="Axis Neo",
        due_date=due, amount_due=Decimal("10000.00"), min_due=Decimal("500.00"),
        account_id=card.id, source="email",
    )
    await db_session.commit()

    # A CC payment for the full amount on the card holding.
    db_session.add(_txn(
        person, card, amount=Decimal("10000.00"), txn_type=TxnType.cc_payment,
        txn_date=due - timedelta(days=1), description_raw="CC PAYMENT",
    ))
    await db_session.commit()

    n = await reconcile_bills(db_session, person.id)
    assert n == 1
    bill = (await db_session.execute(select(Bill))).scalar_one()
    assert bill.status == "paid"
    assert bill.paid_txn_id is not None


async def test_paid_at_uses_transaction_date_not_now(db_session, person_with_card):
    """Prod incident: a backlog swept for the first time stamped every bill
    paid_at = the sweep's wall-clock time, not the real (much earlier) payment
    date — every bill showed a misleading "Paid on {today}"."""
    person, card = person_with_card
    due = date.today() + timedelta(days=3)
    await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="Axis Neo",
        due_date=due, amount_due=Decimal("10000.00"), min_due=Decimal("500.00"),
        account_id=card.id, source="email",
    )
    real_payment_date = due - timedelta(days=40)
    db_session.add(_txn(
        person, card, amount=Decimal("10000.00"), txn_type=TxnType.cc_payment,
        txn_date=real_payment_date, description_raw="CC PAYMENT",
    ))
    await db_session.commit()

    assert await reconcile_bills(db_session, person.id) == 1
    bill = (await db_session.execute(select(Bill))).scalar_one()
    assert bill.paid_at.date() == real_payment_date


async def test_cc_statement_reconciled_by_cross_account_payment(db_session, person_with_card):
    """Prod incident (2026-07-24): a CRED/Paytm-style bill-pay app posts the
    payment as an outgoing debit on the SOURCE account (e.g. a savings
    account), not as an incoming credit on the card itself — the issuer
    doesn't always also send its own card-side confirmation. The matcher must
    fall back to searching other holdings when nothing settles on-card."""
    person, card = person_with_card
    savings = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Salary Account", institution="Axis", currency="INR",
        is_asset=True, metadata_={"last4": "0129"},
    )
    db_session.add(savings)
    due = date.today() + timedelta(days=3)
    await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="Axis Neo",
        due_date=due, amount_due=Decimal("25534.00"), min_due=Decimal("1280.00"),
        account_id=card.id, source="email",
    )
    db_session.add(_txn(
        person, savings, amount=Decimal("-25534.00"), txn_type=TxnType.cc_payment,
        txn_date=due - timedelta(days=1), description_raw="UPI/P2M/CRED Club",
    ))
    await db_session.commit()

    assert await reconcile_bills(db_session, person.id) == 1
    bill = (await db_session.execute(select(Bill))).scalar_one()
    assert bill.status == "paid"


async def test_cross_account_payment_requires_near_exact_amount(db_session, person_with_card):
    """The cross-account fallback must NOT use the on-card's loose
    min_due..1.2x-total band — an outgoing debit from an unrelated account is
    far less inherently trustworthy than a credit landing on the card, so a
    payment that's merely >= min_due (but nowhere near amount_due) must not
    match."""
    person, card = person_with_card
    savings = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Salary Account", institution="Axis", currency="INR",
        is_asset=True, metadata_={"last4": "0129"},
    )
    db_session.add(savings)
    due = date.today() + timedelta(days=3)
    await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="Axis Neo",
        due_date=due, amount_due=Decimal("25534.00"), min_due=Decimal("1280.00"),
        account_id=card.id, source="email",
    )
    # Only the minimum due, on a different account — plausible on-card, not cross-account.
    db_session.add(_txn(
        person, savings, amount=Decimal("-1280.00"), txn_type=TxnType.cc_payment,
        txn_date=due - timedelta(days=1), description_raw="UPI/P2M/CRED Club",
    ))
    await db_session.commit()

    assert await reconcile_bills(db_session, person.id) == 0
    bill = (await db_session.execute(select(Bill))).scalar_one()
    assert bill.status == "open"


async def test_cross_account_payment_must_be_a_debit(db_session, person_with_card):
    """A positive-amount cc_payment-tagged transaction on another account
    (e.g. a refund) must not be mistaken for an outgoing bill payment."""
    person, card = person_with_card
    savings = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Salary Account", institution="Axis", currency="INR",
        is_asset=True, metadata_={"last4": "0129"},
    )
    db_session.add(savings)
    due = date.today() + timedelta(days=3)
    await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="Axis Neo",
        due_date=due, amount_due=Decimal("25534.00"), min_due=Decimal("1280.00"),
        account_id=card.id, source="email",
    )
    db_session.add(_txn(
        person, savings, amount=Decimal("25534.00"), txn_type=TxnType.cc_payment,
        txn_date=due - timedelta(days=1), description_raw="REFUND",
    ))
    await db_session.commit()

    assert await reconcile_bills(db_session, person.id) == 0


async def test_old_backlog_bill_finds_payment_beyond_fixed_lookback(db_session, person_with_card):
    """Prod incident: bills unreconciled for months had their true payment
    excluded by the old fixed 60-day-from-today window, so the matcher fell
    back to a wrong, nearer transaction belonging to a different bill."""
    person, card = person_with_card
    old_due = date.today() - timedelta(days=100)
    await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="HDFC Bank",
        due_date=old_due, amount_due=Decimal("32227.00"), min_due=Decimal("1620.00"),
        account_id=card.id, source="email",
    )
    # The real payment, 95 days ago — well beyond the old fixed 60d lookback.
    real_payment = _txn(
        person, card, amount=Decimal("32227.00"), txn_type=TxnType.cc_payment,
        txn_date=old_due - timedelta(days=5), description_raw="REAL PAYMENT",
    )
    db_session.add(real_payment)
    await db_session.commit()

    assert await reconcile_bills(db_session, person.id) == 1
    bill = (await db_session.execute(select(Bill))).scalar_one()
    assert bill.paid_txn_id == real_payment.id


async def test_same_transaction_not_claimed_by_two_bills(db_session, person_with_card):
    """Prod incident: one ₹34,884 payment got linked to BOTH a ₹34,884 bill
    (correct) and an unrelated ₹32,227 bill (wrong) in the same sweep, because
    the ₹32,227 bill's real payment had aged out of the lookback window and
    nothing stopped a second bill from claiming an already-used transaction."""
    person, card = person_with_card
    due1 = date.today() + timedelta(days=1)
    due2 = date.today() + timedelta(days=2)
    bill1 = await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="HDFC Bank",
        due_date=due1, amount_due=Decimal("34884.00"), min_due=Decimal("1750.00"),
        account_id=card.id, source="email",
    )
    bill2 = await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="HDFC Bank",
        due_date=due2, amount_due=Decimal("32227.00"), min_due=Decimal("1620.00"),
        account_id=card.id, source="email",
    )
    # Only one payment exists in-window; it exactly matches bill1, not bill2.
    payment = _txn(
        person, card, amount=Decimal("34884.00"), txn_type=TxnType.cc_payment,
        txn_date=date.today(), description_raw="CC PAYMENT",
    )
    db_session.add(payment)
    await db_session.commit()

    assert await reconcile_bills(db_session, person.id) == 1
    bill1 = (await db_session.execute(select(Bill).where(Bill.id == bill1.id))).scalar_one()
    bill2 = (await db_session.execute(select(Bill).where(Bill.id == bill2.id))).scalar_one()
    assert bill1.status == "paid"
    assert bill1.paid_txn_id == payment.id
    assert bill2.status == "open"  # must NOT have claimed the same transaction
    assert bill2.paid_txn_id is None


async def test_payment_not_claimed_across_sweeps(db_session, person_with_card):
    """Prod incident: a ₹18,424 payment settled bill1 (₹18,424) in sweep 1. Later,
    bill2 (₹50,679) was created and reconcile ran again — with a fresh empty claimed
    set it wrongly re-claimed the same payment for bill2 (above min_due, in window).
    Fix: pre-populate claimed from already-paid bills before the sweep."""
    person, card = person_with_card
    payment = _txn(
        person, card, amount=Decimal("18424.00"), txn_type=TxnType.cc_payment,
        txn_date=date.today() - timedelta(days=13), description_raw="BBPS PAYMENT",
    )
    db_session.add(payment)
    # Sweep 1: bill1 (exact-match amount) is created and settled.
    bill1 = await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="ICICI Bank ••5008",
        due_date=date.today() - timedelta(days=2), amount_due=Decimal("18424.00"),
        min_due=Decimal("930.00"), account_id=card.id, source="email",
    )
    await db_session.commit()
    assert await reconcile_bills(db_session, person.id) == 1
    bill1 = (await db_session.execute(select(Bill).where(Bill.id == bill1.id))).scalar_one()
    assert bill1.status == "paid"
    assert bill1.paid_txn_id == payment.id

    # Sweep 2: bill2 arrives later (larger, different cycle). The payment is in its
    # -45d window and above its min_due — without the cross-sweep guard it would be
    # wrongly claimed here.
    bill2 = await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="ICICI Bank ••5008",
        due_date=date.today() + timedelta(days=12), amount_due=Decimal("50679.00"),
        min_due=Decimal("2540.00"), account_id=card.id, source="email",
    )
    await db_session.commit()
    assert await reconcile_bills(db_session, person.id) == 0  # no unclaimed payment exists
    bill2 = (await db_session.execute(select(Bill).where(Bill.id == bill2.id))).scalar_one()
    assert bill2.status == "open"
    assert bill2.paid_txn_id is None


async def test_open_bill_does_not_absorb_a_different_already_paid_bills_payment(db_session, person_with_card):
    """Prod incident (2026-08): an HDFC bill got auto-marked paid using a
    ₹25,534 payment that really belonged to an earlier, already-closed bill
    for the exact same amount. The older bill had been closed manually (no
    txn linked) before the payment was even ingested — a card statement
    lists payments as line items, so a payment can land in the ledger weeks
    after the due date it actually settled, i.e. inside the *next* cycle's
    bill's own loose 50%-120% matching band. Since the older bill was no
    longer 'open', nothing stopped the newer bill from wrongly absorbing it —
    even though the amount was ~18% off the newer bill's real total."""
    person, card = person_with_card
    older_due = date.today() - timedelta(days=10)
    newer_due = date.today() + timedelta(days=20)

    older_bill = await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="HDFC Bank ••3410",
        due_date=older_due, amount_due=Decimal("25534.00"), min_due=Decimal("1280.00"),
        account_id=card.id, source="email",
    )
    await mark_paid(db_session, person.id, older_bill.id)  # manual close, no txn linked

    newer_bill = await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="HDFC Bank ••3410",
        due_date=newer_due, amount_due=Decimal("30274.00"), min_due=Decimal("1520.00"),
        account_id=card.id, source="email",
    )
    # The older bill's real payment — lands after that bill was already closed.
    db_session.add(_txn(
        person, card, amount=Decimal("-25534.00"), txn_type=TxnType.cc_payment,
        txn_date=date.today() - timedelta(days=5), description_raw="BPPY CC PAYMENT",
    ))
    await db_session.commit()

    assert await reconcile_bills(db_session, person.id) == 0
    newer_bill = (await db_session.execute(select(Bill).where(Bill.id == newer_bill.id))).scalar_one()
    assert newer_bill.status == "open"
    assert newer_bill.paid_txn_id is None


async def test_wildly_mismatched_amount_rejected_not_force_matched(db_session, person_with_card):
    """Prod incident: a ₹48,222.74 bill got matched to a ₹2,68,900 payment (the
    only candidate left in-window) because nothing capped how bad a "closest"
    match could be. Should stay open instead of linking a clearly wrong txn."""
    person, card = person_with_card
    due = date.today() + timedelta(days=1)
    await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="Axis Bank",
        due_date=due, amount_due=Decimal("48222.74"), min_due=Decimal("2400.00"),
        account_id=card.id, source="email",
    )
    db_session.add(_txn(
        person, card, amount=Decimal("268900.00"), txn_type=TxnType.cc_payment,
        txn_date=date.today(), description_raw="UNRELATED LARGE PAYMENT",
    ))
    await db_session.commit()

    assert await reconcile_bills(db_session, person.id) == 0
    bill = (await db_session.execute(select(Bill))).scalar_one()
    assert bill.status == "open"


async def test_partial_payment_above_min_due_reconciles(db_session, person_with_card):
    person, card = person_with_card
    due = date.today() + timedelta(days=2)
    await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="Axis Neo",
        due_date=due, amount_due=Decimal("10000.00"), min_due=Decimal("500.00"),
        account_id=card.id, source="email",
    )
    db_session.add(_txn(
        person, card, amount=Decimal("600.00"), txn_type=TxnType.cc_payment,
        txn_date=due, description_raw="CC PAYMENT",
    ))
    await db_session.commit()

    assert await reconcile_bills(db_session, person.id) == 1


async def test_unrelated_txn_leaves_bill_open(db_session, person_with_card):
    person, card = person_with_card
    due = date.today() + timedelta(days=3)
    await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="Axis Neo",
        due_date=due, amount_due=Decimal("10000.00"), min_due=Decimal("500.00"),
        account_id=card.id, source="email",
    )
    # A normal purchase, not a payment.
    db_session.add(_txn(
        person, card, amount=Decimal("-300.00"), txn_type=TxnType.standard,
        txn_date=due, description_raw="POS SWIGGY",
    ))
    await db_session.commit()

    assert await reconcile_bills(db_session, person.id) == 0
    bill = (await db_session.execute(select(Bill))).scalar_one()
    assert bill.status == "open"


async def test_utility_reconciled_by_matching_debit(db_session, person_with_card):
    person, card = person_with_card
    # Use a savings holding for the utility debit.
    sav = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Axis Sav", institution="Axis", currency="INR",
        is_asset=True, metadata_={"account_number": "999"},
    )
    db_session.add(sav)
    await db_session.commit()

    due = date.today()
    await upsert_bill(
        db_session, person_id=person.id, kind="utility", biller="Bescom",
        due_date=due, amount_due=Decimal("1200.00"), source="manual",
    )
    db_session.add(_txn(
        person, sav, amount=Decimal("-1200.00"), txn_type=TxnType.standard,
        txn_date=due, description_raw="UPI-BESCOM-bescom@hdfcbank-PAYMENT",
    ))
    await db_session.commit()

    assert await reconcile_bills(db_session, person.id) == 1


# ── upsert_bill re-ingest vs. already-paid status ─────────────────────────────

async def test_reingest_reopens_paid_bill_when_amount_materially_changes(db_session, person_with_card):
    """Prod incident (2026-08-03): a later statement re-ingest silently
    overwrote amount_due on an already-'paid' cc_statement bill. The
    transaction that had settled the bill matched the OLD, smaller amount —
    it can't have paid the new, much larger total — so keeping the bill
    flagged 'paid' hid a real outstanding balance from the Bills page."""
    person, card = person_with_card
    due = date.today() + timedelta(days=5)
    bill = await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="ICICI Bank ••5008",
        due_date=due, amount_due=Decimal("18424.00"), min_due=Decimal("930.00"),
        account_id=card.id, source="email",
    )
    payment = _txn(
        person, card, amount=Decimal("18424.00"), txn_type=TxnType.cc_payment,
        txn_date=due - timedelta(days=1), description_raw="CC PAYMENT",
    )
    db_session.add(payment)
    await db_session.commit()
    await mark_paid(db_session, person.id, bill.id, txn_id=payment.id)
    await db_session.commit()

    # A revised/final statement lands for the same due_date with a much larger total.
    bill = await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="ICICI Bank ••5008",
        due_date=due, amount_due=Decimal("64872.40"), min_due=Decimal("3540.00"),
        account_id=card.id, source="email",
    )
    await db_session.commit()

    assert bill.status == "open"
    assert bill.paid_txn_id is None
    assert bill.paid_at is None
    assert bill.amount_due == Decimal("64872.40")


async def test_reingest_minor_amount_revision_keeps_paid_status(db_session, person_with_card):
    """A small correction (e.g. a fee reversal) on an already-settled bill must
    NOT reopen it — only a change large enough that the linked transaction
    couldn't plausibly have covered it should."""
    person, card = person_with_card
    due = date.today() + timedelta(days=5)
    bill = await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="Axis Neo",
        due_date=due, amount_due=Decimal("10000.00"), min_due=Decimal("500.00"),
        account_id=card.id, source="email",
    )
    payment = _txn(
        person, card, amount=Decimal("10000.00"), txn_type=TxnType.cc_payment,
        txn_date=due - timedelta(days=1), description_raw="CC PAYMENT",
    )
    db_session.add(payment)
    await db_session.commit()
    await mark_paid(db_session, person.id, bill.id, txn_id=payment.id)
    await db_session.commit()

    bill = await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="Axis Neo",
        due_date=due, amount_due=Decimal("10000.50"), min_due=Decimal("500.00"),
        account_id=card.id, source="email",
    )
    await db_session.commit()

    assert bill.status == "paid"
    assert bill.paid_txn_id == payment.id


async def test_reingest_does_not_reopen_manually_paid_bill(db_session, person_with_card):
    """A bill the user marked paid by hand (no linked transaction) must never
    be reopened by an amount refresh — there's no specific transaction proven
    wrong, only the user's own confirmation, which upsert_bill has always
    respected regardless of amount changes."""
    person, card = person_with_card
    due = date.today() + timedelta(days=5)
    bill = await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="HDFC Bank",
        due_date=due, amount_due=Decimal("20000.00"), min_due=Decimal("1000.00"),
        account_id=card.id, source="email",
    )
    await db_session.commit()
    await mark_paid(db_session, person.id, bill.id)  # manual, no txn_id
    await db_session.commit()

    bill = await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="HDFC Bank",
        due_date=due, amount_due=Decimal("45000.00"), min_due=Decimal("2000.00"),
        account_id=card.id, source="email",
    )
    await db_session.commit()

    assert bill.status == "paid"
    assert bill.paid_txn_id is None


async def test_reingest_amount_decrease_keeps_paid_status(db_session, person_with_card):
    """A downward revision (e.g. a dispute credit / fee reversal) must NOT
    reopen an already-paid bill: the linked payment covered the old, larger
    amount, so it still covers a corrected, smaller one. Reopening here would
    spuriously flag a settled bill as due again — the mirror-image of the
    original bug, not a fix for it."""
    person, card = person_with_card
    due = date.today() + timedelta(days=5)
    bill = await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="ICICI Bank ••5008",
        due_date=due, amount_due=Decimal("64872.40"), min_due=Decimal("3540.00"),
        account_id=card.id, source="email",
    )
    payment = _txn(
        person, card, amount=Decimal("64872.40"), txn_type=TxnType.cc_payment,
        txn_date=due - timedelta(days=1), description_raw="CC PAYMENT",
    )
    db_session.add(payment)
    await db_session.commit()
    await mark_paid(db_session, person.id, bill.id, txn_id=payment.id)
    await db_session.commit()

    # A corrected/lower statement lands for the same due_date.
    bill = await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="ICICI Bank ••5008",
        due_date=due, amount_due=Decimal("18424.00"), min_due=Decimal("930.00"),
        account_id=card.id, source="email",
    )
    await db_session.commit()

    assert bill.status == "paid"
    assert bill.paid_txn_id == payment.id
    assert bill.amount_due == Decimal("18424.00")


# ── Recurring materialization ─────────────────────────────────────────────────

async def test_materialize_recurring_creates_subscription_bill(db_session, person_with_card):
    person, card = person_with_card
    sav = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Axis Sav", institution="Axis", currency="INR",
        is_asset=True, metadata_={"account_number": "999"},
    )
    db_session.add(sav)
    await db_session.commit()

    # Three monthly Netflix-like debits, 31-day steps (guarantees 3 distinct
    # calendar months), most recent 20 days ago so next_expected (~last+31)
    # lands inside the 14-day lookahead window.
    for i in range(3):
        db_session.add(_txn(
            person, sav, amount=Decimal("-499.00"), txn_type=TxnType.standard,
            txn_date=date.today() - timedelta(days=20 + 31 * i),
            description_raw="UPI-NETFLIX-netflix@hdfcbank-AUTOPAY",
        ))
    await db_session.commit()

    created = await materialize_recurring_bills(db_session, person.id)
    assert created >= 1
    bills = (await db_session.execute(select(Bill).where(Bill.kind == "subscription"))).scalars().all()
    assert any(b.source == "recurring" for b in bills)


async def test_materialize_recurring_skips_income_series(db_session, person_with_card):
    # A monthly salary credit is a live recurring series (direction='income')
    # whose next_expected falls inside the lookahead window — but it must never
    # be turned into a "subscription" bill (it's money coming in, not due out).
    person, card = person_with_card
    sav = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="IDBI Sav", institution="IDBI", currency="INR",
        is_asset=True, metadata_={"account_number": "26953"},
    )
    db_session.add(sav)
    await db_session.commit()

    for i in range(3):
        db_session.add(_txn(
            person, sav, amount=Decimal("84800.00"), txn_type=TxnType.standard,
            source="sms", txn_date=date.today() - timedelta(days=20 + 31 * i),
            description_raw=(
                "IDBI Bank A/c NN26953 credited for INR 84800.00 through Net Banking. "
                "Bal INR 84800.63 (incl. of chq in clg) as of 03 DEC 18:49 hrs."
            ),
        ))
    await db_session.commit()

    created = await materialize_recurring_bills(db_session, person.id)
    assert created == 0
    bills = (await db_session.execute(select(Bill).where(Bill.kind == "subscription"))).scalars().all()
    assert bills == []


# ── Recurring bill decay: supersede + auto-expire (2026-07-08 audit) ─────────────
#
# Predicted recurring bills used to never retract: a shifted prediction left
# the old due-date's bill open alongside the new one (duplicate reminders),
# and a series the user rejected/dismissed left its last predicted bill
# "overdue" forever. Both are fixed in _supersede_and_expire_recurring_bills,
# tested directly here (bypassing detect_recurring/sync_recurring_series so
# the series/bill state under test is exact, not derived from fabricated
# transaction history).

from api.models.recurring import ACTIVE, REJECTED, RecurringSeries  # noqa: E402
from api.services.bills import _supersede_and_expire_recurring_bills  # noqa: E402


def _series(person, **kw):
    base = dict(
        id=uuid.uuid4(), person_id=person.id,
        merchant_key="netflix", merchant_label="Netflix",
        kind="UPI", cadence="monthly", confidence="high", status=ACTIVE,
        typical_amount=Decimal("499.00"), amount_varies=False,
        occurrences=3, months_seen=3,
        next_expected=date.today() + timedelta(days=5),
    )
    base.update(kw)
    return RecurringSeries(**base)


async def _recurring_bill(db_session, person, source_ref, due_date, **kw):
    bill = await upsert_bill(
        db_session, person_id=person.id, kind="subscription", biller="Netflix",
        due_date=due_date, amount_due=Decimal("499.00"),
        source="recurring", source_ref=source_ref, **kw,
    )
    await db_session.commit()
    return bill


async def test_shifted_prediction_supersedes_old_bill(db_session, person_with_card):
    person, _ = person_with_card
    new_due = date.today() + timedelta(days=5)
    old_due = date.today() - timedelta(days=25)  # the previous next_expected

    series = _series(person, next_expected=new_due)
    db_session.add(series)
    await db_session.commit()

    old_bill = await _recurring_bill(db_session, person, "UPI:netflix", old_due)

    dismissed = await _supersede_and_expire_recurring_bills(db_session, person.id, [series])
    await db_session.commit()

    assert dismissed == 1
    await db_session.refresh(old_bill)
    assert old_bill.status == "dismissed"


async def test_shifted_prediction_leaves_current_bill_open(db_session, person_with_card):
    person, _ = person_with_card
    current_due = date.today() + timedelta(days=5)

    series = _series(person, next_expected=current_due)
    db_session.add(series)
    await db_session.commit()

    current_bill = await _recurring_bill(db_session, person, "UPI:netflix", current_due)

    dismissed = await _supersede_and_expire_recurring_bills(db_session, person.id, [series])
    await db_session.commit()

    assert dismissed == 0
    await db_session.refresh(current_bill)
    assert current_bill.status == "open"


async def test_rejected_series_stale_bill_auto_dismissed(db_session, person_with_card):
    person, _ = person_with_card
    stale_due = date.today() - timedelta(days=20)  # > _STALE_RECURRING_BILL_DAYS (15)

    series = _series(person, status=REJECTED, next_expected=None)
    db_session.add(series)
    await db_session.commit()

    stale_bill = await _recurring_bill(db_session, person, "UPI:netflix", stale_due)

    dismissed = await _supersede_and_expire_recurring_bills(db_session, person.id, [series])
    await db_session.commit()

    assert dismissed == 1
    await db_session.refresh(stale_bill)
    assert stale_bill.status == "dismissed"


async def test_rejected_series_recently_due_bill_not_yet_dismissed(db_session, person_with_card):
    person, _ = person_with_card
    recent_due = date.today() - timedelta(days=3)  # under the 15-day grace window

    series = _series(person, status=REJECTED, next_expected=None)
    db_session.add(series)
    await db_session.commit()

    recent_bill = await _recurring_bill(db_session, person, "UPI:netflix", recent_due)

    dismissed = await _supersede_and_expire_recurring_bills(db_session, person.id, [series])
    await db_session.commit()

    assert dismissed == 0
    await db_session.refresh(recent_bill)
    assert recent_bill.status == "open"


async def test_manual_bill_with_matching_source_ref_never_touched(db_session, person_with_card):
    """Even if a manual/email bill's source_ref happens to collide with a
    recurring series' key, only source='recurring' bills are ever dismissed."""
    person, _ = person_with_card
    old_due = date.today() - timedelta(days=25)

    series = _series(person, next_expected=date.today() + timedelta(days=5))
    db_session.add(series)
    await db_session.commit()

    manual_bill = await upsert_bill(
        db_session, person_id=person.id, kind="subscription", biller="Netflix",
        due_date=old_due, amount_due=Decimal("499.00"),
        source="manual", source_ref="UPI:netflix",
    )
    await db_session.commit()

    dismissed = await _supersede_and_expire_recurring_bills(db_session, person.id, [series])
    await db_session.commit()

    assert dismissed == 0
    await db_session.refresh(manual_bill)
    assert manual_bill.status == "open"


# ── Derived status ──────────────────────────────────────────────────────────────

def test_display_status_transitions():
    today = date.today()

    def bill(due, status="open"):
        b = Bill(person_id=uuid.uuid4(), kind="utility", biller="x",
                 amount_due=Decimal("1"), due_date=due, status=status)
        return b

    assert display_status(bill(today - timedelta(days=1)), today) == "overdue"
    assert display_status(bill(today + timedelta(days=2)), today) == "due_soon"
    assert display_status(bill(today + timedelta(days=30)), today) == "upcoming"
    assert display_status(bill(today, status="paid"), today) == "paid"


# ── list_recent (what GET /v1/bills returns) ───────────────────────────────────────

async def test_list_recent_includes_open_and_recently_settled(db_session, person_with_card):
    person, card = person_with_card
    open_bill = await upsert_bill(
        db_session, person_id=person.id, kind="utility", biller="Bescom",
        due_date=date.today() + timedelta(days=5), amount_due=Decimal("1000.00"), source="manual",
    )
    recently_paid = await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="Axis Neo",
        due_date=date.today() - timedelta(days=5), amount_due=Decimal("1000.00"),
        account_id=card.id, source="email",
    )
    await mark_paid(db_session, person.id, recently_paid.id)
    long_ago_paid = await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="Axis Neo",
        due_date=date.today() - timedelta(days=60), amount_due=Decimal("1000.00"),
        account_id=card.id, source="email",
    )
    await mark_paid(db_session, person.id, long_ago_paid.id)
    await db_session.commit()

    ids = {b.id for b in await list_recent(db_session, person.id)}
    assert ids == {open_bill.id, recently_paid.id}


# ── Digest ────────────────────────────────────────────────────────────────────────

async def test_bill_digest_none_when_nothing_notable(db_session, person_with_card):
    person, card = person_with_card
    # Due far out (>7d) and not overdue → no signal to report.
    await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="Axis Neo",
        due_date=date.today() + timedelta(days=20), amount_due=Decimal("1000.00"),
        account_id=card.id, source="email",
    )
    await db_session.commit()

    assert await bill_digest(db_session, person.id) is None


async def test_bill_digest_detects_cc_amount_anomaly(db_session, person_with_card, monkeypatch):
    person, card = person_with_card
    # Three prior paid statements averaging 1000.
    for i in range(3):
        b = await upsert_bill(
            db_session, person_id=person.id, kind="cc_statement", biller="Axis Neo",
            due_date=date.today() - timedelta(days=30 * (i + 1)), amount_due=Decimal("1000.00"),
            account_id=card.id, source="email",
        )
        await mark_paid(db_session, person.id, b.id)
    # A new bill, due this week, 50% above that average.
    await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="Axis Neo",
        due_date=date.today() + timedelta(days=3), amount_due=Decimal("1500.00"),
        account_id=card.id, source="email",
    )
    await db_session.commit()

    captured = {}

    async def fake_complete_text(prompt: str, max_tokens: int) -> str:
        captured["prompt"] = prompt
        return "  Heads up, Axis Neo is unusually high this month.  "

    monkeypatch.setattr("api.services.bills.complete_text", fake_complete_text)

    text = await bill_digest(db_session, person.id)
    assert text == "Heads up, Axis Neo is unusually high this month."
    assert "50%" in captured["prompt"]


async def test_bill_digest_returns_none_when_llm_skipped(db_session, person_with_card, monkeypatch):
    person, card = person_with_card
    await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="Axis Neo",
        due_date=date.today() + timedelta(days=2), amount_due=Decimal("1000.00"),
        account_id=card.id, source="email",
    )
    await db_session.commit()

    async def fake_complete_text(prompt: str, max_tokens: int) -> str:
        raise LLMSkipped("no key configured")

    monkeypatch.setattr("api.services.bills.complete_text", fake_complete_text)

    assert await bill_digest(db_session, person.id) is None
