"""Add password_hash to persons

Revision ID: 0002
Revises: 0001
Create Date: 2026-05-29
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # NULL = no password set yet (new profile, will be prompted on first login)
    op.execute("ALTER TABLE persons ADD COLUMN IF NOT EXISTS password_hash TEXT")


def downgrade() -> None:
    op.execute("ALTER TABLE persons DROP COLUMN IF EXISTS password_hash")
