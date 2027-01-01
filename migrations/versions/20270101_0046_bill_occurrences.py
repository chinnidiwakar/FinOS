"""Add bill occurrence fields, rejected bill payments, paycheck schedules and calendar feeds.

Revision ID: 0046
Revises: 0045
Create Date: 2027-01-01
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0046"
down_revision = "0045"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("bills", sa.Column("bill_type", sa.String(length=24), nullable=False, server_default="bill"))
    op.add_column("bills", sa.Column("snoozed_until", sa.Date(), nullable=True))
    op.add_column("bills", sa.Column("installment_no", sa.Integer(), nullable=True))
    op.add_column("bills", sa.Column("installment_total", sa.Integer(), nullable=True))
    op.execute("UPDATE bills SET bill_type = 'subscription' WHERE kind = 'subscription'")

    op.create_table(
        "rejected_bill_payments",
        sa.Column("person_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("persons.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("bill_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("bills.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("txn_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("transactions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )

    op.create_table(
        "paycheck_schedules",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("person_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("persons.id", ondelete="CASCADE"), nullable=False),
        sa.Column("label", sa.String(length=100), nullable=False),
        sa.Column("amount", sa.Numeric(18, 4), nullable=False),
        sa.Column("cadence", sa.String(length=16), nullable=False, server_default="monthly"),
        sa.Column("next_date", sa.Date(), nullable=False),
        sa.Column("account_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("holdings.id", ondelete="SET NULL"), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )

    op.create_table(
        "calendar_feeds",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("person_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("persons.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token", sa.String(length=64), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("calendar_feeds")
    op.drop_table("paycheck_schedules")
    op.drop_table("rejected_bill_payments")
    op.drop_column("bills", "installment_total")
    op.drop_column("bills", "installment_no")
    op.drop_column("bills", "snoozed_until")
    op.drop_column("bills", "bill_type")
