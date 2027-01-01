"""Bills occurrence engine: snooze/skip status, candidates, reject memory, price history, calendar."""

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from api.models.bill_occurrences import PaycheckSchedule
from api.models.bills import Bill
from api.models.holdings import Holding
from api.models.persons import Person
from api.models.transactions import Transaction, TxnType
from api.repos import bills as bills_repo
from api.routes.v1.bills import patch_bill
from api.schemas.bills import BillPatch
from api.services.bill_occurrences import (
    BillOccurrenceError,
    calendar_events,
    confirm_bill_payment,
    expand_paycheck_dates,
    payment_candidates,
    price_history,
    reject_bill_payment,
)
from api.services.bills import display_status, series_tolerance


def test_display_status_snoozed_and_skipped():
    today = date(2027, 2, 10)
    bill = Bill(id=uuid.uuid4(), person_id=uuid.uuid4(), kind="utility", biller="X",
                amount_due=Decimal("100"), due_date=date(2027, 2, 1), status="open",
                snoozed_until=date(2027, 2, 12))
    assert display_status(bill, today) == "snoozed"
    bill.snoozed_until = date(2027, 2, 9)
    assert display_status(bill, today) == "overdue"
    bill.snoozed_until = None
    bill.status = "skipped"
    assert display_status(bill, today) == "skipped"


def test_series_tolerance_and_paycheck_expansion():
    assert series_tolerance([]) == Decimal("0.02")
    assert series_tolerance([Decimal("1000")]) == Decimal("0.02")
    assert series_tolerance([Decimal("1000"), Decimal("1000")]) == Decimal("0.02")
    # 900..1100 spread over avg 1000 → (200)/(2000) = 10%
    assert series_tolerance([Decimal("900"), Decimal("1100")]) == Decimal("0.10")
    assert series_tolerance([Decimal("1"), Decimal("100000")]) == Decimal("0.20")

    monthly = expand_paycheck_dates(
        date(2027, 1, 31), "monthly", date(2027, 1, 1), date(2027, 3, 31)
    )
    assert monthly == [date(2027, 1, 31), date(2027, 2, 28), date(2027, 3, 31)]
    biweekly = expand_paycheck_dates(
        date(2027, 2, 1), "biweekly", date(2027, 2, 1), date(2027, 3, 1)
    )
    assert biweekly == [date(2027, 2, 1), date(2027, 2, 15), date(2027, 3, 1)]
    weekly = expand_paycheck_dates(date(2027, 2, 1), "weekly", date(2027, 2, 1), date(2027, 2, 15))
    assert weekly == [date(2027, 2, 1), date(2027, 2, 8), date(2027, 2, 15)]
    # Missing history before range → empty list.
    assert expand_paycheck_dates(date(2027, 5, 1), "monthly", date(2027, 1, 1), date(2027, 2, 1)) == []


def _txn(person, holding, **kw):
    base = dict(
        id=uuid.uuid4(), account_id=holding.id, person_id=person.id,
        txn_date=date(2027, 2, 14), amount=Decimal("-1890.00"),
        description_raw="AIRTEL FIBER BROADBAND", txn_type=TxnType.standard,
        source="statement", source_row_hash=str(uuid.uuid4()),
    )
    base.update(kw)
    return Transaction(**base)


async def _person_account(db_session):
    person = Person(id=uuid.uuid4(), name="Bills Tester")
    db_session.add(person)
    holding = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Axis Savings", institution="Axis", currency="INR",
        is_asset=True, metadata_={"last4": "4821"},
    )
    db_session.add(holding)
    await db_session.commit()
    return person, holding


async def test_candidates_reject_memory_and_confirm_payment(db_session):
    person, holding = await _person_account(db_session)
    bill = await bills_repo.upsert_bill(
        db_session, person_id=person.id, kind="utility", biller="Airtel Fiber",
        due_date=date(2027, 2, 15), amount_due=Decimal("1890"),
        account_id=holding.id, category="wifi", source="manual",
    )
    await db_session.commit()
    txn = _txn(person, holding)
    db_session.add(txn)
    await db_session.commit()

    candidates = await payment_candidates(db_session, person.id, bill.id)
    assert len(candidates) == 1
    assert candidates[0]["txn_id"] == txn.id
    assert candidates[0]["confidence"] == "high"
    assert "biller name" in candidates[0]["reason"]

    # Reject memory hides the candidate from future suggestions.
    await reject_bill_payment(db_session, person.id, bill.id, txn.id)
    assert await payment_candidates(db_session, person.id, bill.id) == []

    # Explicit confirm still works and links the payment.
    paid = await confirm_bill_payment(db_session, person.id, bill.id, txn.id)
    assert paid.status == "paid"
    assert paid.paid_txn_id == txn.id
    assert paid.paid_at == datetime(2027, 2, 14, tzinfo=timezone.utc)

    with pytest.raises(BillOccurrenceError) as exc:
        await confirm_bill_payment(db_session, person.id, bill.id, txn.id)
    assert exc.value.status == 409


async def test_bill_patch_snooze_skip_and_summary_excludes_snoozed(db_session):
    person, holding = await _person_account(db_session)
    bill = await bills_repo.upsert_bill(
        db_session, person_id=person.id, kind="utility", biller="Power Utility",
        due_date=date(2027, 1, 1), amount_due=Decimal("2350"), source="manual",
    )
    await db_session.commit()

    snoozed = await patch_bill(
        bill.id, BillPatch(snoozed_until=date.today().replace(year=date.today().year + 1)), person.id, db_session
    )
    assert snoozed.snoozed_until is not None
    assert snoozed.is_snoozed is True
    assert snoozed.display_status == "snoozed"

    skipped = await patch_bill(bill.id, BillPatch(status="skipped"), person.id, db_session)
    assert skipped.status == "skipped"
    assert skipped.display_status == "skipped"
    assert skipped.is_snoozed is False

    reopened = await patch_bill(bill.id, BillPatch(status="open"), person.id, db_session)
    assert reopened.status == "open"
    assert reopened.snoozed_until is None


async def test_price_history_and_calendar_events(db_session):
    person, holding = await _person_account(db_session)
    jan = await bills_repo.upsert_bill(
        db_session, person_id=person.id, kind="utility", biller="Airtel Fiber ••1234",
        due_date=date(2027, 1, 15), amount_due=Decimal("1000"), source="manual",
    )
    feb = await bills_repo.upsert_bill(
        db_session, person_id=person.id, kind="utility", biller="Airtel Fiber ••1234",
        due_date=date(2027, 2, 15), amount_due=Decimal("1100"), source="manual",
    )
    await db_session.commit()

    history = await price_history(db_session, person.id, feb.id)
    assert [h["bill_id"] for h in history] == [jan.id, feb.id]
    assert history[0]["delta_pct"] is None
    assert history[1]["delta_pct"] == 10.0

    schedule = PaycheckSchedule(
        id=uuid.uuid4(), person_id=person.id, label="Salary",
        amount=Decimal("125000"), cadence="monthly", next_date=date(2027, 2, 1),
        account_id=holding.id, is_active=True,
    )
    db_session.add(schedule)
    await db_session.commit()

    events = await calendar_events(db_session, person.id, date(2027, 2, 1), date(2027, 3, 5))
    feb_events = [e for e in events if e["bill_id"] == feb.id]
    assert len(feb_events) == 1 and feb_events[0]["date"] == date(2027, 2, 15)
    assert feb_events[0]["type"] == "bill"
    pay_events = [e for e in events if e["type"] == "paycheck"]
    assert [e["date"] for e in pay_events] == [date(2027, 2, 1), date(2027, 3, 1)]
    assert pay_events[0]["amount"] == Decimal("125000")
    # jan bill is outside the requested range
    assert all(e["bill_id"] != jan.id for e in events)

    with pytest.raises(BillOccurrenceError):
        await calendar_events(db_session, person.id, date(2027, 3, 1), date(2027, 2, 1))
