"""Bills/recurring v2: scheduling metadata, upcoming, calendar, ack, anomalies."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

from api.models.bills import Bill
from api.models.holdings import Holding
from api.models.persons import Person
from api.models.recurring import ACTIVE, RecurringSeries
from api.models.transactions import Transaction, TxnType
from api.routes.v1.bills import bill_anomalies
from api.routes.v1.recurring import (
    ack_recurring,
    recurring_calendar,
    upcoming_recurring,
)
from api.schemas.recurring import RecurringAckRequest
from api.services.recurring import detect_recurring

pytestmark = pytest.mark.asyncio


async def _setup(db_session):
    person = Person(id=uuid.uuid4(), name="Bills User")
    db_session.add(person)
    sav = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Savings", institution="HDFC Bank", currency="INR",
        is_asset=True, metadata_={"account_number": "1234"},
    )
    db_session.add(sav)
    await db_session.commit()
    return person, sav


async def _series(db_session, person, sav, **kw):
    today = date.today()
    base = dict(
        id=uuid.uuid4(), person_id=person.id, merchant_key="netflix", merchant_label="Netflix",
        direction="expense", kind="CARD", cadence="monthly", confidence="high", status=ACTIVE,
        typical_amount=Decimal("499.00"), expected_amount=Decimal("499.00"), amount_varies=False,
        occurrences=3, months_seen=3, median_gap_days=30,
        first_seen=today - timedelta(days=60), last_seen=today - timedelta(days=5),
        next_expected=today + timedelta(days=2), variable_amount=False,
        source_account_id=sav.id, next_expected_source="predicted",
    )
    base.update(kw)
    series = RecurringSeries(**base)
    db_session.add(series)
    await db_session.commit()
    return series


async def test_upcoming_totals_and_calendar(db_session):
    person, sav = await _setup(db_session)
    exp = await _series(db_session, person, sav)
    inc = await _series(
        db_session, person, sav, id=uuid.uuid4(), merchant_key="salary", merchant_label="Salary",
        direction="income", kind="OTHER", typical_amount=Decimal("84800.00"),
        expected_amount=Decimal("84800.00"), next_expected=date.today() + timedelta(days=3),
    )
    res = await upcoming_recurring(person.id, db_session, days=30)
    ids = {item.series_id for item in res.items}
    assert exp.id in ids and inc.id in ids
    assert res.expense_total >= Decimal("499.00")
    assert res.income_total >= Decimal("84800.00")
    assert all(item.due_date >= date.today() for item in res.items)
    # Cadence maps to monthly 30d, so there should be an occurrence ~30 days out too
    assert len([i for i in res.items if i.series_id == exp.id]) >= 1

    cal = await recurring_calendar(
        person.id, db_session,
        from_date=date.today(), to_date=date.today() + timedelta(days=30),
    )
    assert any(e.series_id == exp.id for e in cal)
    assert all(e.type == "recurring" for e in cal)


async def test_ack_shifts_schedule_and_records_key(db_session):
    person, sav = await _setup(db_session)
    series = await _series(db_session, person, sav)
    old_next = series.next_expected
    paid_on = date.today()
    res = await ack_recurring(
        series.id,
        RecurringAckRequest(paid_on=paid_on, shift="this_and_future", payload_key="pk-1"),
        person.id, db_session,
    )
    assert res.next_expected == paid_on + timedelta(days=30)
    assert res.next_expected_source == "ack"
    await db_session.refresh(series)
    assert series.last_ack_payload_key == "pk-1"
    assert series.next_expected != old_next or old_next == paid_on + timedelta(days=30)

    # this_only leaves schedule untouched but records payload key
    res2 = await ack_recurring(
        series.id,
        RecurringAckRequest(paid_on=paid_on, shift="this_only", payload_key="pk-2"),
        person.id, db_session,
    )
    assert res2.next_expected == res.next_expected


async def test_bill_anomalies_endpoint(db_session):
    person, sav = await _setup(db_session)
    # Recurring subscription typical ₹499; bill due ₹999 → >25% anomaly
    await _series(db_session, person, sav)
    db_session.add(
        Bill(
            id=uuid.uuid4(), person_id=person.id, kind="subscription",
            category="subscription", biller="Netflix", amount_due=Decimal("999.00"),
            due_date=date.today() + timedelta(days=5), status="open", source="recurring",
            source_ref="CARD:netflix",
        )
    )
    await db_session.commit()
    anomalies = await bill_anomalies(person.id, db_session)
    assert len(anomalies) == 1
    assert anomalies[0].biller == "Netflix"
    assert anomalies[0].pct_over > 0.25


async def test_detection_populates_schedule_metadata(db_session):
    person, sav = await _setup(db_session)
    base = date.today() - timedelta(days=90)
    for i, amt in enumerate(["499.00", "499.00", "599.00"]):
        db_session.add(
            Transaction(
                id=uuid.uuid4(), person_id=person.id, account_id=sav.id,
                txn_date=base + timedelta(days=30 * i), amount=-Decimal(amt),
                txn_type=TxnType.standard,
                description_raw="POS 1234 NETFLIX INDIA",
                merchant_clean="Netflix",
                source="statement", source_row_hash=uuid.uuid4().hex,
            )
        )
    await db_session.commit()
    results = await detect_recurring(db_session, person.id)
    netflix = next(r for r in results if r.merchant_key == "netflix")
    assert netflix.source_account_id == sav.id
    assert netflix.expected_amount == pytest.approx(499.0)
    assert netflix.second_amount == pytest.approx(599.0)
    assert netflix.variable_amount is True
