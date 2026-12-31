"""Treat settled bank SMS rows as confirmed proof.

Revision ID: 0039
Revises: 0038
Create Date: 2027-01-01
"""

from alembic import op

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE transactions
        SET is_pending = false,
            confidence = CASE
                WHEN user_category IS NOT NULL THEN 'manual'
                ELSE 'confirmed'
            END
        WHERE source = 'sms'
          AND amount <> 0
          AND is_pending = true
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE transactions
        SET is_pending = true,
            confidence = CASE
                WHEN user_category IS NOT NULL THEN 'manual'
                ELSE 'provisional'
            END
        WHERE source = 'sms'
          AND amount <> 0
          AND observation_count = 1
        """
    )
