"""
Reproduction for the Activity page 500s: GET /v1/ingest/activity,
GET /v1/ingest/activity/unsupported, and POST /v1/ingest/reconcile.

email_messages is a raw-SQL table (no ORM model), so it's created here.
"""

import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from api.models.holdings import Holding
from api.models.persons import Person
from api.routes.v1.ingest import (
    ReconcileRequest,
    activity_log,
    reconcile,
    unsupported_senders,
)

_EMAIL_MESSAGES_DDL = """
CREATE TABLE IF NOT EXISTS email_messages (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    gmail_msg_id    TEXT NOT NULL UNIQUE,
    person_id       UUID NOT NULL REFERENCES persons(id),
    status          TEXT NOT NULL DEFAULT 'processed',
    txn_id          UUID,
    error           TEXT,
    received_at     TIMESTAMPTZ,
    processed_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    sender          TEXT,
    subject         TEXT
)
"""


@pytest_asyncio.fixture(autouse=True)
async def _email_messages_table(db_session):
    """email_messages is raw-SQL-only (no ORM model), so create it per test and
    drop it before the conftest teardown drops the Base tables."""
    await db_session.execute(text("DROP TABLE IF EXISTS email_messages"))
    await db_session.execute(text(_EMAIL_MESSAGES_DDL))
    await db_session.commit()
    yield
    await db_session.execute(text("DROP TABLE IF EXISTS email_messages"))
    await db_session.commit()


async def _seed(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    await db_session.flush()

    holding = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="HDFC", institution="HDFC Bank", currency="INR",
        is_asset=True, metadata_={"account_number": "50100162116816"},
    )
    db_session.add(holding)
    await db_session.commit()

    # one parsed, one skipped (failure), one unresolved
    await db_session.execute(text("""
        INSERT INTO ingest_events
            (channel, person_id, status, sender, subject, raw_body, bank, last4,
             amount, direction, txn_ref, error, txn_id, external_id, received_at, processed_at)
        VALUES
            ('sms', :pid, 'inserted', 'VM-HDFCBK', NULL, 'Rs.100 debited', 'hdfc', '6816',
             100, 'debit', NULL, NULL, NULL, NULL, now(), now()),
            ('sms', :pid, 'skipped', 'VM-HDFCBK', NULL, 'some marketing sms', 'hdfc', NULL,
             NULL, NULL, NULL, NULL, NULL, NULL, now(), now()),
            ('sms', :pid, 'unresolved_account', 'VM-ICICIB', NULL, 'INR 5 debited', 'icici', '9999',
             5, 'debit', NULL, NULL, NULL, NULL, now(), now())
    """), {"pid": str(person.id)})

    # historical email row (pre-ingest_events), plus one already migrated
    await db_session.execute(text("""
        INSERT INTO email_messages
            (gmail_msg_id, person_id, status, error, received_at, processed_at, sender, subject)
        VALUES
            ('m1', :pid, 'skipped', 'no parser', now(), now(), 'alerts@axis.bank', 'NEFT credit'),
            ('m2', :pid, 'processed', NULL, now(), now(), 'alerts@hdfcbank.net', 'UPI txn')
    """), {"pid": str(person.id)})
    await db_session.commit()
    return person, holding


@pytest.mark.asyncio
async def test_activity_log_returns_all_channels(db_session):
    person, _ = await _seed(db_session)
    rows = await activity_log(
        person.id, db_session, channel=None, status=None,
        failures_only=False, limit=100, offset=0,
    )
    assert len(rows) >= 4


@pytest.mark.asyncio
async def test_activity_log_failures_only(db_session):
    person, _ = await _seed(db_session)
    rows = await activity_log(
        person.id, db_session, channel=None, status=None,
        failures_only=True, limit=100, offset=0,
    )
    assert {r.status for r in rows} <= {"skipped", "unresolved_account", "error"}
    assert rows


@pytest.mark.asyncio
async def test_activity_log_channel_filter(db_session):
    person, _ = await _seed(db_session)
    sms = await activity_log(
        person.id, db_session, channel="sms", status=None,
        failures_only=False, limit=100, offset=0,
    )
    assert all(r.channel == "sms" for r in sms)


@pytest.mark.asyncio
async def test_unsupported_senders(db_session):
    person, _ = await _seed(db_session)
    rows = await unsupported_senders(person.id, db_session)
    assert rows
    assert all(r.count >= 1 for r in rows)


@pytest.mark.asyncio
async def test_reconcile_sms_only(db_session):
    person, _ = await _seed(db_session)
    res = await reconcile(ReconcileRequest(include_sms=True, limit=25, offset=0), person.id, db_session)
    assert res.recovered >= 0
