"""
Regression guard: ingest_events rows with person_id=NULL must not leak to
every signed-up user.

Found during the 2026-07-08 deep audit — activity_log, unsupported_senders,
and unknown_accounts all matched `person_id = :pid OR person_id IS NULL`,
so any legacy row recorded via the global SMS_INGEST_API_KEY path (which
has no per-user context) was visible — including raw SMS bodies — to every
person who ever signs up, not just its real owner.
"""

import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from api.models.persons import Person
from api.routes.v1.ingest import activity_log, unsupported_senders, unknown_accounts
from api.services.ingest_log import record_event

# ingest_events and dismissed_untracked_accounts are raw-SQL/Alembic-only
# tables (no ORM model), so the shared create_tables fixture — which only
# runs Base.metadata.create_all — never creates them. Mirror migrations
# 0010 and 0018 here so these DB-backed tests have somewhere to write.
_INGEST_EVENTS_DDL = """
    CREATE TABLE IF NOT EXISTS ingest_events (
        id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        channel      TEXT NOT NULL,
        person_id    UUID REFERENCES persons(id),
        status       TEXT NOT NULL,
        sender       TEXT,
        subject      TEXT,
        raw_body     TEXT,
        bank         TEXT,
        last4        TEXT,
        amount       NUMERIC(14, 2),
        direction    TEXT,
        txn_ref      TEXT,
        error        TEXT,
        txn_id       UUID REFERENCES transactions(id),
        external_id  TEXT,
        received_at  TIMESTAMPTZ,
        processed_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
"""
_DISMISSED_ACCOUNTS_DDL = """
    CREATE TABLE IF NOT EXISTS dismissed_untracked_accounts (
        id           SERIAL PRIMARY KEY,
        person_id    UUID NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
        bank         TEXT NOT NULL,
        last4        TEXT NOT NULL,
        dismissed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (person_id, bank, last4)
    )
"""
# activity_log's UNION arm reads historical email_messages rows — also
# raw-SQL/Alembic-only, needs the same treatment.
_EMAIL_MESSAGES_DDL = """
    CREATE TABLE IF NOT EXISTS email_messages (
        id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        gmail_msg_id    TEXT NOT NULL,
        person_id       UUID NOT NULL REFERENCES persons(id),
        status          TEXT NOT NULL DEFAULT 'processed',
        txn_id          UUID REFERENCES transactions(id),
        error           TEXT,
        sender          TEXT,
        subject         TEXT,
        received_at     TIMESTAMPTZ,
        processed_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (person_id, gmail_msg_id)
    )
"""


_RAW_TABLE_NAMES = ["ingest_events", "dismissed_untracked_accounts", "email_messages"]


async def _drop_raw_tables(session):
    for name in _RAW_TABLE_NAMES:
        await session.execute(text(f"DROP TABLE IF EXISTS {name} CASCADE"))
    await session.commit()


@pytest_asyncio.fixture(autouse=True)
async def _raw_sql_tables(db_session):
    # Drop first (CASCADE, idempotent): these tables live outside the ORM's
    # create_tables/drop_all lifecycle, so a prior run that errored before
    # reaching its own teardown can leave them behind — starting clean makes
    # this fixture immune to that instead of accumulating cruft across runs.
    await _drop_raw_tables(db_session)
    await db_session.execute(text(_INGEST_EVENTS_DDL))
    await db_session.execute(text(_DISMISSED_ACCOUNTS_DDL))
    await db_session.execute(text(_EMAIL_MESSAGES_DDL))
    await db_session.commit()
    yield
    # Drop again before create_tables' own teardown runs (LIFO) — otherwise
    # Base.metadata.drop_all() tries to drop `transactions`/`persons` while
    # these tables' FKs (untracked by the ORM) still reference them.
    await _drop_raw_tables(db_session)


@pytest.mark.asyncio
async def test_activity_log_excludes_other_null_person_rows(db_session):
    viewer = Person(id=uuid.uuid4(), name="Viewer")
    db_session.add(viewer)
    await db_session.commit()

    # A legacy row recorded with no person context (global-key path).
    await record_event(
        db_session, channel="sms", status="skipped",
        person_id=None, sender="AD-AXISBK-S", raw_body="secret SMS body",
    )

    events = await activity_log(
        viewer.id, db_session, channel=None, status=None, failures_only=False, limit=100, offset=0,
    )
    assert events == []


@pytest.mark.asyncio
async def test_activity_log_offset_paginates(db_session):
    viewer = Person(id=uuid.uuid4(), name="Viewer")
    db_session.add(viewer)
    await db_session.commit()

    for i in range(5):
        await record_event(
            db_session, channel="sms", status="inserted",
            person_id=viewer.id, sender=f"sender-{i}",
        )

    page1 = await activity_log(
        viewer.id, db_session, channel=None, status=None, failures_only=False, limit=2, offset=0,
    )
    page2 = await activity_log(
        viewer.id, db_session, channel=None, status=None, failures_only=False, limit=2, offset=2,
    )

    assert len(page1) == 2
    assert len(page2) == 2
    assert {e.id for e in page1}.isdisjoint({e.id for e in page2})


@pytest.mark.asyncio
async def test_unsupported_senders_excludes_other_null_person_rows(db_session):
    viewer = Person(id=uuid.uuid4(), name="Viewer")
    db_session.add(viewer)
    await db_session.commit()

    await record_event(
        db_session, channel="sms", status="skipped",
        person_id=None, sender="AD-AXISBK-S", raw_body="secret SMS body",
    )

    rows = await unsupported_senders(viewer.id, db_session)
    assert rows == []


@pytest.mark.asyncio
async def test_unknown_accounts_excludes_other_null_person_rows(db_session):
    viewer = Person(id=uuid.uuid4(), name="Viewer")
    db_session.add(viewer)
    await db_session.commit()

    await record_event(
        db_session, channel="sms", status="unresolved_account",
        person_id=None, sender="AD-KOTAKB-S", bank="kotak", last4="3703",
    )

    rows = await unknown_accounts(viewer.id, db_session)
    assert rows == []
