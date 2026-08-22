"""Add email_messages table for Gmail ingestion idempotency

Revision ID: 0006
Revises: 0005
Create Date: 2026-06-06

Stores one row per Gmail message ID that has been processed.
Dual-layer idempotency: this table + the Gmail finos/processed label.
gmail_history_id is a checkpoint for future incremental history.list polling.
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS email_messages (
            id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            gmail_msg_id    TEXT NOT NULL UNIQUE,
            person_id       UUID NOT NULL REFERENCES persons(id),
            status          TEXT NOT NULL DEFAULT 'processed',
            txn_id          UUID REFERENCES transactions(id),
            error           TEXT,
            received_at     TIMESTAMPTZ,
            processed_at    TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_email_messages_person_id
        ON email_messages(person_id)
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_email_messages_processed_at
        ON email_messages(processed_at)
    """)

    # Checkpoint for incremental Gmail history polling (populated after first full scan).
    op.execute("""
        CREATE TABLE IF NOT EXISTS app_state (
            key     TEXT PRIMARY KEY,
            value   TEXT NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS email_messages")
    op.execute("DROP TABLE IF EXISTS app_state")
