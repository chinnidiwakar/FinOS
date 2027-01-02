"""
Regression guard: a non-PDF statement attachment (CSV/XLSX/TXT) must be
routed to the statement-ingest path, not the transaction-alert parser.

Found during the 2026-07-08 deep audit — process_message/reconcile_message
re-filtered _extract_attachments()'s output down to ".pdf" only, even though
_extract_attachments (and the parser registry) support csv/xlsx/txt too
(Axis CC's XLSX-on-request statement, HDFC's TXT format). A bank mailing one
of those silently fell through to the txn-alert parser and landed "skipped"
— the same silent-miss class as the Kotak incident.
"""

import email.message
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from api.models.persons import Person
from api.services import email_ingest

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
_RAW_TABLES = ["email_messages", "ingest_events"]


async def _drop_raw_tables(session):
    for name in _RAW_TABLES:
        await session.execute(text(f"DROP TABLE IF EXISTS {name} CASCADE"))
    await session.commit()


@pytest_asyncio.fixture(autouse=True)
async def _raw_sql_tables(db_session):
    await _drop_raw_tables(db_session)
    await db_session.execute(text(_EMAIL_MESSAGES_DDL))
    await db_session.execute(text(_INGEST_EVENTS_DDL))
    await db_session.commit()
    yield
    await _drop_raw_tables(db_session)


class _FakeGmailClient:
    """Duck-typed stand-in — process_message only calls get_raw/add_label."""

    def __init__(self, raw: bytes):
        self._raw = raw
        self.labels_added: list[str] = []

    async def get_raw(self, msg_id: str) -> bytes:
        return self._raw

    async def add_label(self, msg_id: str, label: str) -> None:
        self.labels_added.append(label)


def _build_raw_email_with_attachment(filename: str) -> bytes:
    msg = email.message.EmailMessage()
    msg["From"] = "statements@axis.bank.in"
    msg["Subject"] = "Your Axis CC Statement"
    msg["Date"] = "Mon, 08 Jul 2026 10:00:00 +0000"
    msg.set_content("See attached statement.")
    msg.add_attachment(b"dummy content", maintype="application", subtype="octet-stream", filename=filename)
    return msg.as_bytes()


@pytest.mark.asyncio
async def test_csv_attachment_routes_to_statement_path_not_txn_alert(db_session, monkeypatch):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    await db_session.commit()

    raw = _build_raw_email_with_attachment("statement.csv")
    client = _FakeGmailClient(raw)

    statement_calls = []
    txn_alert_calls = []

    async def fake_process_statement_attachment(db, msg_id, sender, subject, filename, content, person_id, email_text=None):
        statement_calls.append(filename)
        return "inserted", 3, "1234", None

    async def fake_process_txn_alert(*args, **kwargs):
        txn_alert_calls.append(args)
        return "skipped", None, None, None, None, None, None

    monkeypatch.setattr(email_ingest, "_process_statement_attachment", fake_process_statement_attachment)
    monkeypatch.setattr(email_ingest, "_process_txn_alert", fake_process_txn_alert)

    status = await email_ingest.process_message(db_session, client, "msg-1", person.id)

    assert statement_calls == ["statement.csv"]
    assert txn_alert_calls == []
    assert status == "inserted"


@pytest.mark.asyncio
async def test_xlsx_attachment_routes_to_statement_path_not_txn_alert(db_session, monkeypatch):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    await db_session.commit()

    raw = _build_raw_email_with_attachment("statement.xlsx")
    client = _FakeGmailClient(raw)

    statement_calls = []

    async def fake_process_statement_attachment(db, msg_id, sender, subject, filename, content, person_id, email_text=None):
        statement_calls.append(filename)
        return "inserted", 1, "1234", None

    async def fake_process_txn_alert(*args, **kwargs):
        raise AssertionError("txn-alert path should not run for a statement attachment")

    monkeypatch.setattr(email_ingest, "_process_statement_attachment", fake_process_statement_attachment)
    monkeypatch.setattr(email_ingest, "_process_txn_alert", fake_process_txn_alert)

    status = await email_ingest.process_message(db_session, client, "msg-2", person.id)

    assert statement_calls == ["statement.xlsx"]
    assert status == "inserted"
