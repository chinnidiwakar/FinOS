"""Add portfolio_targets for allocation drift/rebalance targets.

Revision ID: 0047
Revises: 0046
Create Date: 2027-01-01
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "portfolio_targets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("person_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("persons.id", ondelete="CASCADE"), nullable=False),
        sa.Column("bucket", sa.String(length=24), nullable=False),
        sa.Column("target_pct", sa.Numeric(6, 2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("person_id", "bucket", name="uq_portfolio_targets_person_bucket"),
    )


def downgrade() -> None:
    op.drop_table("portfolio_targets")
