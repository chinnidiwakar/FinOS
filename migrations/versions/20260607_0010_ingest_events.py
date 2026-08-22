"""Unified ingest activity log — ingest_events table

Revision ID: 0010
Revises: 0009
Create Date: 2026-06-07

Replaces the ephemeral Redis SMS ring buffer with a persistent, person-scoped
activity table shared by both the SMS and email ingest paths. Stores raw body
text for failed/skipped messages so missing bank parsers can be diagnosed and
built from real samples.

Status vocabulary (shared by both channels):
  inserted / merged / duplicate / already_processed /
  skipped / unresolved_account / error
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS ingest_events (
            id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            channel      TEXT NOT NULL,          -- 'sms' | 'email'
            person_id    UUID REFERENCES persons(id),  -- NULL if account unresolvable
            status       TEXT NOT NULL,          -- see vocabulary above
            sender       TEXT,                   -- phone/SMS-sender or email From:
            subject      TEXT,                   -- email Subject: (null for SMS)
            raw_body     TEXT,                   -- populated only for failure statuses
            bank         TEXT,
            last4        TEXT,
            amount       NUMERIC(14, 2),
            direction    TEXT,                   -- 'debit' | 'credit'
            txn_ref      TEXT,
            error        TEXT,
            txn_id       UUID REFERENCES transactions(id),
            external_id  TEXT,                   -- gmail_msg_id for email
            received_at  TIMESTAMPTZ,
            processed_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_ingest_events_processed_at
        ON ingest_events(processed_at DESC)
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_ingest_events_channel_status
        ON ingest_events(channel, status)
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_ingest_events_person_id
        ON ingest_events(person_id)
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS ingest_events")
