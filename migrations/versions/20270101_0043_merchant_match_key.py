"""Store a normalized merchant match key on each transaction.

Revision ID: 0043
Revises: 0042
Create Date: 2027-01-01
"""

from alembic import op
import sqlalchemy as sa

revision = "0043"
down_revision = "0042"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("transactions", sa.Column("merchant_match_key", sa.String(), nullable=True))
    op.execute(
        """
        UPDATE transactions
        SET merchant_match_key = NULLIF(
            lower(
                regexp_replace(
                    btrim(coalesce(nullif(btrim(merchant_clean), ''), description_raw)),
                    '\\s+',
                    ' ',
                    'g'
                )
            ),
            ''
        )
        """
    )
    op.create_index(
        "ix_transactions_merchant_match_key",
        "transactions",
        ["merchant_match_key"],
    )


def downgrade() -> None:
    op.drop_index("ix_transactions_merchant_match_key", table_name="transactions")
    op.drop_column("transactions", "merchant_match_key")
