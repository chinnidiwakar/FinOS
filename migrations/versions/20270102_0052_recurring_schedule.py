"""Recurring scheduling metadata (expected amounts, source account, ack state).

Revision ID: 0052
Revises: 0051
Create Date: 2027-01-02
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0052"
down_revision = "0051"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("recurring_series", sa.Column("expected_amount", sa.Numeric(18, 4), nullable=True))
    op.add_column("recurring_series", sa.Column("second_amount", sa.Numeric(18, 4), nullable=True))
    op.add_column(
        "recurring_series",
        sa.Column("variable_amount", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.add_column(
        "recurring_series",
        sa.Column("source_account_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "recurring_series",
        sa.Column(
            "next_expected_source", sa.String(length=16), nullable=False, server_default="predicted"
        ),
    )
    op.add_column(
        "recurring_series", sa.Column("last_ack_payload_key", sa.String(length=128), nullable=True)
    )
    op.create_foreign_key(
        "fk_recurring_series_source_account_id",
        "recurring_series",
        "holdings",
        ["source_account_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_recurring_series_source_account_id", "recurring_series", ["source_account_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_recurring_series_source_account_id", table_name="recurring_series")
    op.drop_constraint(
        "fk_recurring_series_source_account_id", "recurring_series", type_="foreignkey"
    )
    op.drop_column("recurring_series", "last_ack_payload_key")
    op.drop_column("recurring_series", "next_expected_source")
    op.drop_column("recurring_series", "source_account_id")
    op.drop_column("recurring_series", "variable_amount")
    op.drop_column("recurring_series", "second_amount")
    op.drop_column("recurring_series", "expected_amount")
