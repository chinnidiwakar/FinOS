"""Add user_mfa, loans, retirement_plans, and web_push_subscriptions tables.

Revision ID: 0037
Revises: 0036
Create Date: 2026-12-25
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_mfa",
        sa.Column("person_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("persons.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("secret_encrypted", sa.Text(), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("backup_codes_hash", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("enabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "loans",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("person_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("persons.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("lender", sa.String(length=120), nullable=True),
        sa.Column("loan_type", sa.String(length=40), nullable=False, server_default="personal"),
        sa.Column("principal_amount", sa.Numeric(18, 4), nullable=False),
        sa.Column("outstanding_balance", sa.Numeric(18, 4), nullable=False),
        sa.Column("annual_interest_rate", sa.Numeric(6, 3), nullable=False),
        sa.Column("tenure_months", sa.Integer(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("emi_amount", sa.Numeric(18, 4), nullable=False),
        sa.Column("emi_day", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("holding_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("holdings.id", ondelete="SET NULL"), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_loans_person_id", "loans", ["person_id"])

    op.create_table(
        "retirement_plans",
        sa.Column("person_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("persons.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("current_age", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("retirement_age", sa.Integer(), nullable=False, server_default="55"),
        sa.Column("life_expectancy", sa.Integer(), nullable=False, server_default="85"),
        sa.Column("current_corpus", sa.Numeric(18, 4), nullable=False, server_default="0"),
        sa.Column("monthly_contribution", sa.Numeric(18, 4), nullable=False, server_default="0"),
        sa.Column("monthly_expense_today", sa.Numeric(18, 4), nullable=False, server_default="50000"),
        sa.Column("expected_return_pct", sa.Numeric(6, 3), nullable=False, server_default="10.000"),
        sa.Column("inflation_pct", sa.Numeric(6, 3), nullable=False, server_default="6.000"),
        sa.Column("safe_withdrawal_pct", sa.Numeric(6, 3), nullable=False, server_default="4.000"),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "web_push_subscriptions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("person_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("persons.id", ondelete="CASCADE"), nullable=False),
        sa.Column("endpoint", sa.Text(), nullable=False, unique=True),
        sa.Column("p256dh", sa.Text(), nullable=False),
        sa.Column("auth", sa.Text(), nullable=False),
        sa.Column("user_agent", sa.String(length=255), nullable=True),
        sa.Column("notify_bills", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("notify_large_txns", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("notify_price_changes", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_web_push_subscriptions_person_id", "web_push_subscriptions", ["person_id"])


def downgrade() -> None:
    op.drop_index("ix_web_push_subscriptions_person_id", table_name="web_push_subscriptions")
    op.drop_table("web_push_subscriptions")
    op.drop_table("retirement_plans")
    op.drop_index("ix_loans_person_id", table_name="loans")
    op.drop_table("loans")
    op.drop_table("user_mfa")
