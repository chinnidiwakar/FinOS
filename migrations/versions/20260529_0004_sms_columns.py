"""Add source and txn_ref to transactions

Revision ID: 0004
Revises: 0003
Create Date: 2026-05-29
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # source: where the transaction came from
    op.execute("""
        ALTER TABLE transactions
        ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'statement'
    """)
    # txn_ref: UPI/NEFT/IMPS reference number — used for cross-source dedup
    op.execute("""
        ALTER TABLE transactions
        ADD COLUMN IF NOT EXISTS txn_ref TEXT
    """)
    # Partial index — only rows that have a ref need fast lookup
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_transactions_txn_ref
        ON transactions(txn_ref) WHERE txn_ref IS NOT NULL
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_transactions_source
        ON transactions(source)
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_transactions_txn_ref")
    op.execute("DROP INDEX IF EXISTS ix_transactions_source")
    op.execute("ALTER TABLE transactions DROP COLUMN IF EXISTS txn_ref")
    op.execute("ALTER TABLE transactions DROP COLUMN IF EXISTS source")
