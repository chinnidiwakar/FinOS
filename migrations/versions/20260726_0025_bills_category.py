"""Add bills.category — finer-grained grouping than kind for the /bills UI.

Revision ID: 0025
Revises: 0024
Create Date: 2026-07-26

`kind` ("cc_statement" | "utility" | "subscription") is too coarse to
group utility bills by type — electricity, gas, Wi-Fi and mobile bills all
share kind="utility" with nothing else distinguishing them. The bill-email
parser (parsers/bill_email_parser.py) already knows the real category at
ingest time (BillNotice.category), it just wasn't being persisted anywhere.

Existing rows get category backfilled here from kind + a light biller-name
match (electricity board / gas / Airtel Wi-Fi / Airtel Mobile keywords) —
best-effort for historical bills created before this column existed, not
a source of truth going forward (new bills always pass category explicitly
at creation time).
"""

from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE bills ADD COLUMN IF NOT EXISTS category VARCHAR")

    op.execute("UPDATE bills SET category = 'credit_card' WHERE kind = 'cc_statement' AND category IS NULL")
    op.execute("UPDATE bills SET category = 'subscription' WHERE kind = 'subscription' AND category IS NULL")
    op.execute("""
        UPDATE bills SET category = 'wifi'
        WHERE kind = 'utility' AND category IS NULL AND biller ILIKE '%wi-fi%'
    """)
    op.execute("""
        UPDATE bills SET category = 'mobile'
        WHERE kind = 'utility' AND category IS NULL AND biller ILIKE '%mobile%'
    """)
    op.execute("""
        UPDATE bills SET category = 'gas'
        WHERE kind = 'utility' AND category IS NULL AND biller ILIKE '%gas%'
    """)
    op.execute("""
        UPDATE bills SET category = 'electricity'
        WHERE kind = 'utility' AND category IS NULL AND (
            biller ILIKE '%electricity%' OR biller ILIKE '%bijli%' OR biller ILIKE '%vidyut%'
            OR biller ILIKE '%bescom%' OR biller ILIKE '%bses%' OR biller ILIKE '%dhbvn%'
            OR biller ILIKE '%power%' OR biller ILIKE '%discom%'
        )
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE bills DROP COLUMN IF EXISTS category")
