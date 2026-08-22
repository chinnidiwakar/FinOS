"""dismissed_untracked_accounts — user-rejected account suggestions

Revision ID: 0018
Revises: 0017
Create Date: 2026-07-02

Stores (person_id, bank, last4) pairs the user has explicitly dismissed
from the "Transactions from untracked accounts" card. The unique constraint
means a pair can only be dismissed once; re-dismissing is a no-op.
"""

from alembic import op
import sqlalchemy as sa

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dismissed_untracked_accounts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("person_id", sa.UUID(as_uuid=True), sa.ForeignKey("persons.id", ondelete="CASCADE"), nullable=False),
        sa.Column("bank", sa.Text, nullable=False),
        sa.Column("last4", sa.Text, nullable=False),
        sa.Column("dismissed_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("person_id", "bank", "last4", name="uq_dismissed_untracked_person_bank_last4"),
    )
    op.create_index("ix_dismissed_untracked_person", "dismissed_untracked_accounts", ["person_id"])


def downgrade() -> None:
    op.drop_table("dismissed_untracked_accounts")
