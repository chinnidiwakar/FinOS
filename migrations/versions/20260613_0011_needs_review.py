"""Add needs_review column to transactions

Revision ID: 0011
Revises: 0010
Create Date: 2026-06-13

Flags transactions where auto-categorization was uncertain (LLM said it was
unsure). Cleared when the user manually sets user_category.
"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE transactions
        ADD COLUMN IF NOT EXISTS needs_review BOOLEAN NOT NULL DEFAULT FALSE
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_transactions_needs_review
        ON transactions(needs_review)
        WHERE needs_review = TRUE
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_transactions_needs_review")
    op.execute("ALTER TABLE transactions DROP COLUMN IF EXISTS needs_review")
