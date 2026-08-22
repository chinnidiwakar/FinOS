"""Add persons.is_demo — flags the nightly-reset public demo account.

Revision ID: 0020
Revises: 0019
Create Date: 2026-07-08
"""

from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE persons ADD COLUMN IF NOT EXISTS is_demo BOOLEAN NOT NULL DEFAULT false")


def downgrade() -> None:
    op.execute("ALTER TABLE persons DROP COLUMN IF EXISTS is_demo")
