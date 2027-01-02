"""Add retirement return volatility assumption for Monte Carlo reports.

Revision ID: 0048
Revises: 0047
Create Date: 2027-01-02
"""

from alembic import op
import sqlalchemy as sa

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "retirement_plans",
        sa.Column(
            "return_volatility_pct",
            sa.Numeric(6, 3),
            nullable=False,
            server_default=sa.text("12.000"),
        ),
    )


def downgrade() -> None:
    op.drop_column("retirement_plans", "return_volatility_pct")
