"""IDBI SMS sender default + recurring_series.direction (income series)

Revision ID: 0049
Revises: 0048
Create Date: 2027-01-02

Two coordinated changes for recurring income (salary) tracking:

1. `sms_sender_rules` — seed the IDBI Bank sender pattern (`idbibk`) for every
   existing person, matching the updated DEFAULT_SMS_SENDER_RULES. Android's
   SMS forwarder only uploads senders on the server allowlist, so without this
   row IDBI salary credits never reach POST /v1/ingest/sms.
   (`parsers/sms_parser.py` gained a dedicated IDBI parser in the same change.)

2. `recurring_series.direction` — 'expense' (outgoing payments, the previous
   behaviour and the default) or 'income' (recurring credits: salary, pension,
   rent received, interest). The recurring detector now scans both directions;
   income series are surfaced via /v1/recurring but never materialized as
   subscription bills and excluded from price-change alerts.
"""

from alembic import op
import sqlalchemy as sa

revision = "0049"
down_revision = "0048"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "recurring_series",
        sa.Column(
            "direction",
            sa.String(16),
            nullable=False,
            server_default=sa.text("'expense'"),
        ),
    )
    op.execute("""
        INSERT INTO sms_sender_rules (person_id, sender_pattern, provider, kind)
        SELECT p.id, 'idbibk', 'IDBI Bank', 'bank'
        FROM persons p
        ON CONFLICT (person_id, sender_pattern) DO NOTHING
    """)


def downgrade() -> None:
    op.execute("""
        DELETE FROM sms_sender_rules
        WHERE sender_pattern = 'idbibk' AND provider = 'IDBI Bank' AND kind = 'bank'
    """)
    op.drop_column("recurring_series", "direction")
