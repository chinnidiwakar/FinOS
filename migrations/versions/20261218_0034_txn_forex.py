"""Add typed forex fields to transactions

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-18

Foreign-currency card alerts only carry the foreign value; the INR figure is
known once the statement settles it. Until now that value lived only as a
"[USD 2.00]" prefix in description_raw and amount was 0 (or, for ICICI emails,
wrongly held the USD number). These nullable columns make it explicit:

  fx_currency    original currency code ('USD', ...), NULL for INR rows
  fx_amount      original foreign amount
  fx_inr_amount  settled INR, set when the statement merges

Existing INR rows keep all three NULL, so nothing about them changes.
"""

from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE transactions ADD COLUMN IF NOT EXISTS fx_currency VARCHAR(3)")
    op.execute("ALTER TABLE transactions ADD COLUMN IF NOT EXISTS fx_amount NUMERIC(18,4)")
    op.execute("ALTER TABLE transactions ADD COLUMN IF NOT EXISTS fx_inr_amount NUMERIC(18,4)")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_transactions_fx_currency "
        "ON transactions (fx_currency) WHERE fx_currency IS NOT NULL"
    )
    # Backfill from the existing "[USD 2.00]" description prefix.
    op.execute(
        r"""
        UPDATE transactions
        SET fx_currency = (regexp_match(description_raw, '^\[([A-Z]{3})\s'))[1],
            fx_amount   = replace((regexp_match(description_raw, '^\[[A-Z]{3}\s([\d,.]+)\]'))[1], ',', '')::numeric
        WHERE fx_currency IS NULL
          AND description_raw ~ '^\[[A-Z]{3}\s[\d,]+(\.\d+)?\]'
        """
    )
    # A forex row's `amount` is an INR column: ICICI emails had put the USD
    # figure there. Park it as the foreign value and zero the INR until settled.
    op.execute("UPDATE transactions SET amount = 0 WHERE fx_currency IS NOT NULL AND amount <> 0")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_transactions_fx_currency")
    op.execute("ALTER TABLE transactions DROP COLUMN IF EXISTS fx_inr_amount")
    op.execute("ALTER TABLE transactions DROP COLUMN IF EXISTS fx_amount")
    op.execute("ALTER TABLE transactions DROP COLUMN IF EXISTS fx_currency")
