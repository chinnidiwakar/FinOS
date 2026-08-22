"""
bills.category — finer-grained grouping than kind (electricity/gas/wifi/
mobile all share kind="utility") — and paid_via — the settlement-provenance
label the /bills page uses to distinguish "auto-detected via Amazon Pay" from
"auto-matched to a bank transaction" from "marked manually" (previously these
first two were indistinguishable: both leave paid_txn_id null).
"""

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
import pytest_asyncio

from api.models.holdings import Holding
from api.models.persons import Person
from api.models.transactions import Transaction, TxnType
from api.repos.bills import mark_paid, upsert_bill
from api.routes.v1.bills import _paid_via, _to_read
from api.services.bills import settle_bill_by_account

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def person(db_session):
    p = Person(id=uuid.uuid4(), name="Test")
    db_session.add(p)
    await db_session.commit()
    return p


async def test_upsert_bill_persists_category(db_session, person):
    bill = await upsert_bill(
        db_session, person_id=person.id, kind="utility", biller="Adani Total Gas ••100",
        due_date=date(2026, 8, 1), amount_due=Decimal("700.00"), source="email",
        category="gas",
    )
    assert bill.category == "gas"


async def test_upsert_bill_refreshes_category_on_conflict(db_session, person):
    await upsert_bill(
        db_session, person_id=person.id, kind="utility", biller="Airtel Wi-Fi ••011",
        due_date=date(2026, 8, 1), amount_due=Decimal("1000.00"), source="email",
        category=None,
    )
    updated = await upsert_bill(
        db_session, person_id=person.id, kind="utility", biller="Airtel Wi-Fi ••011",
        due_date=date(2026, 8, 1), amount_due=Decimal("1100.00"), source="email",
        category="wifi",
    )
    assert updated.category == "wifi"


async def test_upsert_bill_category_defaults_none(db_session, person):
    bill = await upsert_bill(
        db_session, person_id=person.id, kind="utility", biller="BESCOM",
        due_date=date(2026, 8, 1), amount_due=Decimal("1499.00"), source="manual",
    )
    assert bill.category is None


def test_paid_via_none_when_open():
    class _B:
        status = "open"
        paid_txn_id = None
        source_ref = None
    assert _paid_via(_B()) is None


def test_paid_via_bank_transaction_when_txn_linked():
    class _B:
        status = "paid"
        paid_txn_id = uuid.uuid4()
        source_ref = None
    assert _paid_via(_B()) == "bank_transaction"


def test_paid_via_amazon_pay_when_source_ref_marked():
    class _B:
        status = "paid"
        paid_txn_id = None
        source_ref = "amazonpay:BC01ABCDEF"
    assert _paid_via(_B()) == "amazon_pay"


def test_paid_via_manual_otherwise():
    class _B:
        status = "paid"
        paid_txn_id = None
        source_ref = "no-reply:9998887771"  # creation-time dedup key, not a settlement marker
    assert _paid_via(_B()) == "manual"


async def test_to_read_includes_category_and_paid_via(db_session, person):
    bill = await upsert_bill(
        db_session, person_id=person.id, kind="utility", biller="Adani Total Gas ••100",
        due_date=date(2026, 8, 1), amount_due=Decimal("700.00"), source="email", category="gas",
    )
    read = _to_read(bill, date(2026, 7, 26))
    assert read.category == "gas"
    assert read.paid_via is None


async def test_settle_bill_by_account_marks_paid_via_amazon_pay(db_session, person):
    await upsert_bill(
        db_session, person_id=person.id, kind="utility", biller="DHBVN ••3943430000",
        due_date=date(2026, 8, 3), amount_due=Decimal("10894.00"), source="email", category="electricity",
    )
    settled = await settle_bill_by_account(
        db_session, person.id, kind="utility", account_ref="3943430000",
        paid_at=date(2026, 7, 26), bbps_ref="EU0162079db1a77f4f3c",
    )
    assert settled is not None
    await db_session.refresh(settled)  # settle_bill_by_account commits internally, expiring attrs
    read = _to_read(settled, date(2026, 7, 26))
    assert read.paid_via == "amazon_pay"
    assert settled.source_ref == "amazonpay:EU0162079db1a77f4f3c"


async def test_settle_bill_by_account_without_bbps_ref_still_marks_amazon_pay(db_session, person):
    await upsert_bill(
        db_session, person_id=person.id, kind="utility", biller="Adani Total Gas ••100",
        due_date=date(2026, 8, 2), amount_due=Decimal("700.00"), source="email", category="gas",
    )
    settled = await settle_bill_by_account(
        db_session, person.id, kind="utility", account_ref="100", paid_at=date(2026, 8, 1),
    )
    assert settled is not None
    assert _paid_via(settled) == "amazon_pay"


async def test_mark_paid_manually_has_no_source_ref_marker(db_session, person):
    bill = await upsert_bill(
        db_session, person_id=person.id, kind="utility", biller="BESCOM",
        due_date=date(2026, 8, 1), amount_due=Decimal("1499.00"), source="manual",
    )
    paid = await mark_paid(db_session, person.id, bill.id)
    assert _paid_via(paid) == "manual"


async def test_bank_transaction_match_takes_priority_label(db_session, person):
    """A bill settled by the merchant/amount sweep (reconcile_bills) links a
    real transaction — that's paid_via="bank_transaction" even if source_ref
    happens to still hold its creation-time value."""
    holding = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Sav", institution="Axis", currency="INR", is_asset=True, metadata_={},
    )
    db_session.add(holding)
    bill = await upsert_bill(
        db_session, person_id=person.id, kind="utility", biller="BESCOM",
        due_date=date(2026, 8, 1), amount_due=Decimal("1499.00"), source="manual",
    )
    txn = Transaction(
        id=uuid.uuid4(), account_id=holding.id, person_id=person.id,
        txn_date=date(2026, 8, 1), amount=Decimal("-1499.00"), description_raw="x",
        txn_type=TxnType.standard, source="statement", source_row_hash=str(uuid.uuid4()),
    )
    db_session.add(txn)
    await db_session.commit()
    paid = await mark_paid(
        db_session, person.id, bill.id, txn_id=txn.id,
        paid_at=datetime(2026, 8, 1, tzinfo=timezone.utc),
    )
    assert _paid_via(paid) == "bank_transaction"
