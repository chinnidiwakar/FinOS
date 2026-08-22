"""Add connector_settings — per-person encrypted credentials for Groww, CAMS, etc.

Revision ID: 0019
Revises: 0018
Create Date: 2026-07-02

Stores one row per (person_id, connector, key) with an Fernet-encrypted value.
Connectors: "groww" (totp_token, totp_secret), "cams" (pan, cas_password).
"""

from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS connector_settings (
            id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            person_id   UUID NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
            connector   TEXT NOT NULL,
            key         TEXT NOT NULL,
            value       TEXT NOT NULL,
            created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (person_id, connector, key)
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_connector_settings_person ON connector_settings(person_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS connector_settings")
