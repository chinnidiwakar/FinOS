"""Custom categories and amount bounds on category rules.

Revision ID: 0040
Revises: 0039
Create Date: 2027-01-01
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_categories",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("person_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("persons.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("person_id", "name", name="uq_user_categories_person_name"),
    )
    op.create_index("ix_user_categories_person_id", "user_categories", ["person_id"])
    op.add_column("category_rules", sa.Column("amount_min", sa.Numeric(18, 4), nullable=True))
    op.add_column("category_rules", sa.Column("amount_max", sa.Numeric(18, 4), nullable=True))
    op.add_column("category_rules", sa.Column("amount_exact", sa.Numeric(18, 4), nullable=True))


def downgrade() -> None:
    op.drop_column("category_rules", "amount_exact")
    op.drop_column("category_rules", "amount_max")
    op.drop_column("category_rules", "amount_min")
    op.drop_index("ix_user_categories_person_id", table_name="user_categories")
    op.drop_table("user_categories")
