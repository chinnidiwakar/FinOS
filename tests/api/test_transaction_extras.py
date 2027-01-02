"""Transaction extras: suggestions, recurring link, reconciled, locks, bulk, fees, FX."""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from api.models.holdings import Holding
from api.models.persons import Person
from api.models.planning import Tag, TransactionTag
from api.models.recurring import RecurringSeries
from api.models.transactions import Transaction, TxnType
from api.routes.v1.transactions import (
    bulk_update_transactions,
    create_manual_transaction,
    mark_transaction_recurring,
    name_suggestions,
    unmark_transaction_recurring,
    update_category,
    update_manual_transaction,
    update_notes,
    update_reconciled,
)
from api.schemas.transactions import (
    BulkUpdateRequest,
    CategoryUpdate,
    NoteUpdate,
    ReconciledUpdate,
    RecurringLinkRequest,
    TransactionCreate,
    TransactionUpdate,
)
from api.services.matcher import Candidate, match_or_insert
from api.services.transfer_matching import confirm_transfer_match, TransferMatchError

pytestmark = pytest.mark.asyncio


async def _setup(db_session):
    person = Person(id=uuid.uuid4(), name="Txn User")
    db_session.add(person)
    sav = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Savings", institution="HDFC Bank", currency="INR",
        is_asset=True, metadata_={"account_number": "1234"},
    )
    other = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Other", institution="ICICI Bank", currency="INR",
        is_asset=True, metadata_={"account_number": "5678"},
    )
    db_session.add_all([sav, other])
    await db_session.commit()
    return person, sav, other


def _txn(person, holding, **kw):
    base = dict(
        id=uuid.uuid4(), person_id=person.id, account_id=holding.id,
        txn_date=date(2026, 12, 1), amount=Decimal("-500.00"),
        txn_type=TxnType.standard, description_raw="UPI SWIGGY ORDER",
        merchant_clean="Swiggy", source="manual", source_row_hash=uuid.uuid4().hex,
    )
    base.update(kw)
    return Transaction(**base)


async def test_name_suggestions_merges_history_and_catalog(db_session):
    person, sav, _ = await _setup(db_session)
    db_session.add(_txn(person, sav, merchant_clean="Swiggy Instamart"))
    db_session.add(_txn(person, sav, merchant_clean="Swiggy Dineout"))
    await db_session.commit()
    res = await name_suggestions(db_session, person.id, q="swig", account_id=None)
    assert any("Swiggy" in s for s in res)
    assert len(res) <= 10
    assert await name_suggestions(db_session, person.id, q="zzzzzzzz", account_id=None) == []


async def test_mark_and_unmark_transaction_recurring(db_session):
    person, sav, _ = await _setup(db_session)
    txn = _txn(person, sav, description_raw="UPI NETFLIX SUBSCRIPTION", merchant_clean="Netflix", amount=Decimal("-499.00"))
    db_session.add(txn)
    await db_session.commit()
    linked = await mark_transaction_recurring(txn.id, RecurringLinkRequest(cadence="monthly"), db_session, person.id)
    assert linked.recurring_series_id is not None
    series = await db_session.get(RecurringSeries, linked.recurring_series_id)
    assert series is not None
    assert series.status == "confirmed"
    assert series.direction == "expense"
    assert series.cadence == "monthly"
    assert Decimal(str(series.typical_amount)) == Decimal("499.00")

    # Marking again reuses the same series rather than duplicating it
    linked2 = await mark_transaction_recurring(txn.id, RecurringLinkRequest(cadence="monthly"), db_session, person.id)
    assert linked2.recurring_series_id == linked.recurring_series_id

    unlinked = await unmark_transaction_recurring(txn.id, db_session, person.id)
    assert unlinked.recurring_series_id is None


async def test_reconciled_flag_and_bulk_update_clears_and_tags(db_session):
    person, sav, _ = await _setup(db_session)
    t1 = _txn(person, sav, notes="keep")
    t2 = _txn(person, sav, notes="old", merchant_clean="Old Merchant")
    tag = Tag(id=uuid.uuid4(), person_id=person.id, name="trip")
    db_session.add_all([t1, t2, tag])
    await db_session.commit()

    res = await update_reconciled(t1.id, ReconciledUpdate(reconciled=True), db_session, person.id)
    assert res.reconciled_at is not None
    res = await update_reconciled(t1.id, ReconciledUpdate(reconciled=False), db_session, person.id)
    assert res.reconciled_at is None

    await bulk_update_transactions(
        BulkUpdateRequest(ids=[t1.id, t2.id], notes=None, merchant=None, tag_ids=[tag.id], tag_op="add", reconciled=True),
        db_session, person.id,
    )
    await db_session.refresh(t1)
    await db_session.refresh(t2)
    assert t1.notes is None
    assert t2.notes is None
    assert t2.merchant_clean is None
    assert t1.reconciled_at is not None
    links = (await db_session.execute(
        TransactionTag.__table__.select().where(TransactionTag.transaction_id.in_([t1.id, t2.id]))
    )).all()
    assert len(links) == 2

    await bulk_update_transactions(
        BulkUpdateRequest(ids=[t1.id], tag_ids=[tag.id], tag_op="remove"),
        db_session, person.id,
    )
    links = (await db_session.execute(
        TransactionTag.__table__.select().where(TransactionTag.transaction_id == t1.id)
    )).all()
    assert links == []


async def test_edits_lock_fields_and_matcher_preserves_them(db_session):
    person, sav, _ = await _setup(db_session)
    # SMS-sourced row the user then annotates (source SMS < statement authority)
    txn = _txn(person, sav, source="sms", txn_ref="REF123456", description_raw="SMS DESC", amount=Decimal("-500.00"))
    db_session.add(txn)
    await db_session.commit()

    await update_category(txn.id, CategoryUpdate(user_category="Food & Dining"), db_session, person.id)
    await update_notes(txn.id, NoteUpdate(notes="my note"), db_session, person.id)
    await db_session.refresh(txn)
    assert "user_category" in txn.locked_fields
    assert "notes" in txn.locked_fields

    # Manually lock description + amount through the manual update path on a manual row
    manual = _txn(person, sav, description_raw="OLD", amount=Decimal("-100.00"))
    db_session.add(manual)
    await db_session.commit()
    updated = await update_manual_transaction(
        manual.id,
        TransactionUpdate(description="custom name", amount=Decimal("150.00"), notes="manual note"),
        db_session, person.id,
    )
    assert "description_raw" in updated.locked_fields
    assert "amount" in updated.locked_fields

    # Matcher: statement (higher authority) merges into SMS row with locked description/amount
    txn.locked_fields = ["description_raw", "amount"]
    await db_session.commit()
    txn_id, status = await match_or_insert(
        db_session,
        Candidate(
            account_id=sav.id, person_id=person.id, txn_date=date(2026, 12, 1),
            amount=Decimal("-505.00"), description_raw="STATEMENT ROW", source="statement",
            txn_type=TxnType.standard, txn_ref="REF123456",
        ),
    )
    assert txn_id == txn.id
    assert status == "merged"
    await db_session.refresh(txn)
    assert txn.description_raw == "SMS DESC"
    assert txn.amount == Decimal("-500.00")


async def test_manual_create_fx_fee_and_transfer_fee_tolerance(db_session):
    person, sav, other = await _setup(db_session)
    created = await create_manual_transaction(
        TransactionCreate(
            account_id=sav.id, txn_date=date(2026, 12, 2), amount=Decimal("100.00"),
            direction="debit", description="USD spend",
            fx_currency="usd", fx_amount=Decimal("1.50"), fx_rate=Decimal("66.67"),
            fee_amount=Decimal("10.00"),
            counter_account_id=other.id,
        ),
        db_session, person.id,
    )
    assert created.fx_currency == "USD"
    assert created.fee_amount == Decimal("10.00")
    legs = (await db_session.execute(
        Transaction.__table__.select().where(Transaction.person_id == person.id)
    )).all()
    debit = next(r for r in legs if r.amount < 0)
    credit = next(r for r in legs if r.amount > 0)
    assert debit.description_raw == "USD spend"
    assert credit.description_raw.count("Savings") == 1  # route suffix on dest leg

    # Confirming a transfer pair with a fee allows the amount gap
    a = _txn(person, sav, amount=Decimal("-1000.00"), description_raw="TO OTHER", source="statement")
    b = _txn(person, other, amount=Decimal("985.00"), description_raw="FROM SAVINGS", source="statement")
    db_session.add_all([a, b])
    await db_session.commit()
    with pytest.raises(TransferMatchError):
        await confirm_transfer_match(db_session, person.id, a.id, b.id, "funds_movement")
    pair_id = await confirm_transfer_match(db_session, person.id, a.id, b.id, "funds_movement", Decimal("15.00"))
    assert pair_id
    await db_session.refresh(a)
    assert a.fee_amount == Decimal("15.00")
