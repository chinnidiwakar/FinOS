"""Auth revamp: add is_active to persons, backfill Arun email

Revision ID: 0007
Revises: 0006
Create Date: 2026-06-07

Adds:
- persons.is_active (BOOLEAN NOT NULL DEFAULT true)
  Used to enable/disable accounts without deletion. Login rejects inactive.
- Backfills email for the oldest person (Arun) if email is currently null.
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE persons ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT true"
    )
    # Backfill email for the oldest person only when it is still null.
    # Change 'hello@example.com' if the account was registered with a different address.
    op.execute("""
        UPDATE persons
        SET email = 'hello@example.com'
        WHERE id = (SELECT id FROM persons ORDER BY created_at LIMIT 1)
          AND email IS NULL
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE persons DROP COLUMN IF EXISTS is_active")
