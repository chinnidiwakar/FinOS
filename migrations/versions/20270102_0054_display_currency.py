"""Multi-currency preference: person display currency.

Revision ID: 0054
Revises: 0053
Create Date: 2027-01-02
"""

from alembic import op
import sqlalchemy as sa

revision = "0054"
down_revision = "0053"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "persons",
        sa.Column("display_currency", sa.String(length=3), nullable=False, server_default="INR"),
    )


def downgrade() -> None:
    op.drop_column("persons", "display_currency")
