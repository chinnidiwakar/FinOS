"""Add sender + subject to email_messages for ingest visibility

Revision ID: 0009
Revises: 0008
Create Date: 2026-06-07

Captures the From/Subject of every email the poller touches so the Connections
page can show what was read and which messages failed to parse (status
'skipped' / 'unresolved_account' / 'error') — making parser gaps debuggable.
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE email_messages ADD COLUMN IF NOT EXISTS sender TEXT")
    op.execute("ALTER TABLE email_messages ADD COLUMN IF NOT EXISTS subject TEXT")


def downgrade() -> None:
    op.execute("ALTER TABLE email_messages DROP COLUMN IF EXISTS subject")
    op.execute("ALTER TABLE email_messages DROP COLUMN IF EXISTS sender")
