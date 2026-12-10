"""Add auto_reconcile flag to bills so reopened bills stay open.

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-10
"""

import sqlalchemy as sa
from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "bills",
        sa.Column("auto_reconcile", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )


def downgrade() -> None:
    op.drop_column("bills", "auto_reconcile")
