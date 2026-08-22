"""Add confidence + observation_count for cross-source matching

Revision ID: 0005
Revises: 0004
Create Date: 2026-05-30

Adds the lifecycle columns the matcher needs:
  - confidence:        'provisional' | 'confirmed' | 'manual'
  - observation_count: how many sources back this canonical transaction

Backfill:
  - existing SMS rows (source='sms', is_pending=true) → 'provisional'
  - everything else (statements, manual)              → 'confirmed'
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE transactions
        ADD COLUMN IF NOT EXISTS confidence TEXT NOT NULL DEFAULT 'confirmed'
    """)
    op.execute("""
        ALTER TABLE transactions
        ADD COLUMN IF NOT EXISTS observation_count INT NOT NULL DEFAULT 1
    """)

    # Backfill: SMS-sourced pending rows are provisional until a statement confirms them.
    op.execute("""
        UPDATE transactions
        SET confidence = 'provisional'
        WHERE source = 'sms' AND is_pending = true
    """)
    # User-edited categories imply manual review → treat as authoritative.
    op.execute("""
        UPDATE transactions
        SET confidence = 'manual'
        WHERE user_category IS NOT NULL
    """)

    # Index for the matcher's Tier-1 candidate lookup (account + date + amount).
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_transactions_match
        ON transactions(account_id, txn_date, amount)
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_transactions_match")
    op.execute("ALTER TABLE transactions DROP COLUMN IF EXISTS observation_count")
    op.execute("ALTER TABLE transactions DROP COLUMN IF EXISTS confidence")
