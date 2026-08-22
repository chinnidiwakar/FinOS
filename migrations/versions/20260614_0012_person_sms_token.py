"""Add per-person sms_ingest_token to persons

Revision ID: 0012
Revises: 0011
Create Date: 2026-06-14

Per-user SMS ingest token. The Android app sends it as X-API-Key; the ingest
endpoint resolves token → person so each SMS maps deterministically to one user
(replacing the global SMS_INGEST_API_KEY, which stays as a legacy fallback).
Minted lazily on first view, so no backfill here.
"""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE persons
        ADD COLUMN IF NOT EXISTS sms_ingest_token VARCHAR
    """)
    op.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS ix_persons_sms_ingest_token
        ON persons(sms_ingest_token)
        WHERE sms_ingest_token IS NOT NULL
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_persons_sms_ingest_token")
    op.execute("ALTER TABLE persons DROP COLUMN IF EXISTS sms_ingest_token")
