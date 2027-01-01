"""Keep transaction merchant text when a catalog merchant is deleted.

Revision ID: 0042
Revises: 0041
Create Date: 2027-01-01
"""

from alembic import op

revision = "0042"
down_revision = "0041"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("transactions_merchant_id_fkey", "transactions", type_="foreignkey")
    op.create_foreign_key(
        "transactions_merchant_id_fkey",
        "transactions",
        "merchants",
        ["merchant_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_transactions_merchant_id", "transactions", ["merchant_id"])


def downgrade() -> None:
    op.drop_index("ix_transactions_merchant_id", table_name="transactions")
    op.drop_constraint("transactions_merchant_id_fkey", "transactions", type_="foreignkey")
    op.create_foreign_key(
        "transactions_merchant_id_fkey",
        "transactions",
        "merchants",
        ["merchant_id"],
        ["id"],
    )
