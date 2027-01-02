"""Transaction extras: recurring link, reconciled flag, transfer fees, locked fields.

Revision ID: 0051
Revises: 0050
Create Date: 2027-01-02
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0051"
down_revision = "0050"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "transactions",
        sa.Column("recurring_series_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "transactions", sa.Column("reconciled_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("transactions", sa.Column("fx_rate", sa.Numeric(18, 8), nullable=True))
    op.add_column("transactions", sa.Column("fee_amount", sa.Numeric(18, 4), nullable=True))
    op.add_column(
        "transactions",
        sa.Column(
            "locked_fields",
            postgresql.JSONB(),
            nullable=False,
            server_default="[]",
        ),
    )
    op.create_foreign_key(
        "fk_transactions_recurring_series_id",
        "transactions",
        "recurring_series",
        ["recurring_series_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_transactions_recurring_series_id", "transactions", ["recurring_series_id"]
    )
    op.create_index("ix_transactions_reconciled_at", "transactions", ["reconciled_at"])


def downgrade() -> None:
    op.drop_index("ix_transactions_reconciled_at", table_name="transactions")
    op.drop_index("ix_transactions_recurring_series_id", table_name="transactions")
    op.drop_constraint(
        "fk_transactions_recurring_series_id", "transactions", type_="foreignkey"
    )
    op.drop_column("transactions", "locked_fields")
    op.drop_column("transactions", "fee_amount")
    op.drop_column("transactions", "fx_rate")
    op.drop_column("transactions", "reconciled_at")
    op.drop_column("transactions", "recurring_series_id")
