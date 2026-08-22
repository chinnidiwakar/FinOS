"""Add role to persons (admin | user)

Revision ID: 0003
Revises: 0002
Create Date: 2026-05-29
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE persons ADD COLUMN IF NOT EXISTS role TEXT NOT NULL DEFAULT 'user'")
    # First person created is the admin (Arun)
    op.execute("""
        UPDATE persons SET role = 'admin'
        WHERE id = (SELECT id FROM persons ORDER BY created_at LIMIT 1)
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE persons DROP COLUMN IF EXISTS role")
