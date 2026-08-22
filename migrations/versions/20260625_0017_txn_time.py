"""Add txn_time to transactions — time-of-day, when known

Revision ID: 0017
Revises: 0016
Create Date: 2026-06-25

Bank/CC statements only carry a date, no time. SMS and email alerts arrive
with an exact timestamp but it was being discarded after date-parsing. This
column lets the matcher persist that timestamp's time component so same-day
transactions can be ordered by actual time-of-day instead of falling back to
arbitrary DB order. Nullable — stays empty for statement-only transactions.
"""

from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE transactions ADD COLUMN IF NOT EXISTS txn_time TIME")


def downgrade() -> None:
    op.execute("ALTER TABLE transactions DROP COLUMN IF EXISTS txn_time")
