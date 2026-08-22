"""Add statement_secrets table for encrypted per-person PDF unlock data

Revision ID: 0013
Revises: 0012
Create Date: 2026-06-14

Stores Fernet-encrypted DOB and per-holding overrides (name_on_card, explicit
password). One row per person — the ingest pipeline reads this to auto-derive
the password needed to open password-protected bank statement PDFs.
"""

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS statement_secrets (
            person_id   UUID PRIMARY KEY REFERENCES persons(id) ON DELETE CASCADE,
            dob_enc     TEXT,
            overrides_enc TEXT,
            created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS statement_secrets")
