"""Insurance policy_premiums and policy_documents tables (Phases 2 & 3).

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-10
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "policy_premiums",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("policy_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("insurance_policies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("expected_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("actual_amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("paid_date", sa.Date(), nullable=True),
        sa.Column("payment_status", sa.String(), nullable=False, server_default="upcoming"),
        sa.Column("payment_method", sa.String(), nullable=True),
        sa.Column("transaction_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("bill_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("bills.id", ondelete="SET NULL"), nullable=True),
        sa.Column("receipt_document_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("insurer_reference", sa.String(), nullable=True),
        sa.Column("source", sa.String(), nullable=False, server_default="schedule"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_policy_premiums_policy_due", "policy_premiums", ["policy_id", "due_date"], unique=True)

    op.create_table(
        "policy_documents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("policy_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("insurance_policies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_type", sa.String(), nullable=False),
        sa.Column("document_name", sa.String(), nullable=False),
        sa.Column("storage_reference", sa.String(), nullable=False),
        sa.Column("content_type", sa.String(), nullable=True),
        sa.Column("file_size", sa.Integer(), nullable=True),
        sa.Column("issue_date", sa.Date(), nullable=True),
        sa.Column("expiry_date", sa.Date(), nullable=True),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("source", sa.String(), nullable=False, server_default="user_upload"),
        sa.Column("verification_status", sa.String(), nullable=False, server_default="unverified"),
        sa.Column("metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )
    op.create_index("ix_policy_documents_policy_id", "policy_documents", ["policy_id"])


def downgrade() -> None:
    op.drop_index("ix_policy_documents_policy_id", table_name="policy_documents")
    op.drop_table("policy_documents")
    op.drop_index("ix_policy_premiums_policy_due", table_name="policy_premiums")
    op.drop_table("policy_premiums")
