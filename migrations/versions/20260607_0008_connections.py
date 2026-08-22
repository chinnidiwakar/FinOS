"""Per-profile service connections (OAuth connectors)

Revision ID: 0008
Revises: 0007
Create Date: 2026-06-07

Adds:
- connections: one row per (person, provider, external account) holding
  Fernet-encrypted OAuth tokens, an auto_sync toggle, and sync status. Replaces
  the global GMAIL_* env credentials for the email ingest pipeline.
- Fixes a latent multi-mailbox bug: email_messages.gmail_msg_id was globally
  UNIQUE, so two profiles' mailboxes sharing a Gmail message id would silently
  cross-block. Dedup key becomes (person_id, gmail_msg_id).
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS connections (
            id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            person_id         UUID NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
            provider          TEXT NOT NULL,
            external_account  TEXT,
            access_token      TEXT,
            refresh_token     TEXT NOT NULL,
            token_expires_at  TIMESTAMPTZ,
            scopes            TEXT,
            status            TEXT NOT NULL DEFAULT 'active',
            auto_sync         BOOLEAN NOT NULL DEFAULT true,
            last_synced_at    TIMESTAMPTZ,
            last_error        TEXT,
            created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (person_id, provider, external_account)
        )
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_connections_person_id
        ON connections(person_id)
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_connections_provider_active
        ON connections(provider, status)
    """)

    # ── email_messages dedup: global UNIQUE(gmail_msg_id) → UNIQUE(person_id, gmail_msg_id) ──
    op.execute("ALTER TABLE email_messages DROP CONSTRAINT IF EXISTS email_messages_gmail_msg_id_key")
    op.execute("""
        ALTER TABLE email_messages
        ADD CONSTRAINT email_messages_person_gmail_msg_id_key
        UNIQUE (person_id, gmail_msg_id)
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE email_messages DROP CONSTRAINT IF EXISTS email_messages_person_gmail_msg_id_key")
    op.execute("""
        ALTER TABLE email_messages
        ADD CONSTRAINT email_messages_gmail_msg_id_key UNIQUE (gmail_msg_id)
    """)
    op.execute("DROP TABLE IF EXISTS connections")
