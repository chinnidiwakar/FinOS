"""
Axis CC "statement generated" SMS → bill reminder, end to end through
POST /v1/ingest/sms.

Real gap found via /activity's parser-gap card: AD-AXISBK-S statement-generated
SMS were silently "skipped" forever — bills only got created from the CC PDF
email path, so this is the same missing-reminder class as the HDFC CC bug
fixed 2026-07-22, just via a different channel.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import select

from api.models.bills import Bill
from api.models.holdings import Holding
from api.models.persons import Person
from api.repos import persons as persons_repo

pytestmark = pytest.mark.asyncio

AXIS_STATEMENT_SMS = (
    "Your statement for Axis Bank Credit Card no. XX5184 is generated.\n"
    "Due on: 01-08-26\n"
    "Total amt: INR  Dr. 1323.1\n"
    "Min amt due: INR  Dr. 100.00\n"
    "Pay at axis.ba"
)

HDFC_STATEMENT_SMS = (
    "Statement Generated:\n"
    "For HDFC Bank Credit Card XX3410.\n"
    "View: https://1.hdfc.bank.in/HDFCBK/a/yac6JT\n"
    "Pay: https://1.hdfc.bank.in/HDFCBK/a/14pn6KF"
)


@pytest_asyncio.fixture
async def person_with_axis_card(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    card = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="credit_card",
        nickname="Axis Neo", institution="Axis Bank", currency="INR",
        is_asset=False, metadata_={"last4": "5184"},
    )
    db_session.add(card)
    await db_session.commit()
    token = await persons_repo.ensure_sms_token(db_session, person.id)
    return person, card, token


async def test_axis_statement_sms_creates_bill(client, db_session, person_with_axis_card):
    person, card, token = person_with_axis_card

    resp = await client.post(
        "/v1/ingest/sms",
        headers={"X-API-Key": token},
        json={"body": AXIS_STATEMENT_SMS, "sender": "AD-AXISBK-S", "received_at": "2026-07-13T12:08:42"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "bill_created"

    res = await db_session.execute(select(Bill).where(Bill.person_id == person.id))
    bill = res.scalar_one()
    assert bill.kind == "cc_statement"
    assert bill.biller == "Axis Bank ••5184"
    assert bill.amount_due == Decimal("1323.1")
    assert bill.min_due == Decimal("100.00")
    assert bill.due_date == date(2026, 8, 1)
    assert bill.account_id == card.id
    assert bill.source == "sms"


async def test_axis_statement_sms_no_matching_card_is_skipped(client, db_session):
    person = Person(id=uuid.uuid4(), name="NoCard")
    db_session.add(person)
    await db_session.commit()
    token = await persons_repo.ensure_sms_token(db_session, person.id)

    resp = await client.post(
        "/v1/ingest/sms",
        headers={"X-API-Key": token},
        json={"body": AXIS_STATEMENT_SMS, "sender": "AD-AXISBK-S", "received_at": "2026-07-13T12:08:42"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "skipped"

    res = await db_session.execute(select(Bill).where(Bill.person_id == person.id))
    assert res.scalar_one_or_none() is None


async def test_hdfc_statement_sms_has_no_amount_stays_skipped(client, db_session):
    # HDFC's variant is link-only — no bill can be built from it, so this
    # documents current (correct) behavior rather than a bug.
    person = Person(id=uuid.uuid4(), name="HDFCUser")
    db_session.add(person)
    card = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="credit_card",
        nickname="HDFC Tata Infinity", institution="HDFC Bank", currency="INR",
        is_asset=False, metadata_={"last4": "3410"},
    )
    db_session.add(card)
    await db_session.commit()
    token = await persons_repo.ensure_sms_token(db_session, person.id)

    resp = await client.post(
        "/v1/ingest/sms",
        headers={"X-API-Key": token},
        json={"body": HDFC_STATEMENT_SMS, "sender": "AD-HDFCBK-S", "received_at": "2026-07-16T11:17:49"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "skipped"

    res = await db_session.execute(select(Bill).where(Bill.person_id == person.id))
    assert res.scalar_one_or_none() is None
