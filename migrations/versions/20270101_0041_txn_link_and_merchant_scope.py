"""Person-scoped merchants and transfer pairing that preserves bank refs.

Revision ID: 0041
Revises: 0040
Create Date: 2027-01-01
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "merchants",
        sa.Column("person_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("persons.id", ondelete="CASCADE"), nullable=True),
    )
    op.create_index("ix_merchants_person_id", "merchants", ["person_id"])
    op.drop_constraint("merchants_canonical_name_key", "merchants", type_="unique")
    op.execute(
        "CREATE UNIQUE INDEX uq_merchants_global_name ON merchants (lower(canonical_name)) WHERE person_id IS NULL"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_merchants_person_name ON merchants (person_id, lower(canonical_name)) WHERE person_id IS NOT NULL"
    )
    op.add_column(
        "transactions",
        sa.Column("transfer_pair_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_index("ix_transactions_transfer_pair_id", "transactions", ["transfer_pair_id"])


def downgrade() -> None:
    op.drop_index("ix_transactions_transfer_pair_id", table_name="transactions")
    op.drop_column("transactions", "transfer_pair_id")
    op.execute("DROP INDEX IF EXISTS uq_merchants_person_name")
    op.execute("DROP INDEX IF EXISTS uq_merchants_global_name")
    op.create_unique_constraint("merchants_canonical_name_key", "merchants", ["canonical_name"])
    op.drop_index("ix_merchants_person_id", table_name="merchants")
    op.drop_column("merchants", "person_id")
