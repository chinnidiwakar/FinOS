"""Add holding_valuations.synced_at — real sync timestamp, distinct from as_of_date.

Revision ID: 0026
Revises: 0025
Create Date: 2026-08-07

as_of_date is a plain DATE representing "which trading day's NAV/price this
is," not "when we actually synced." The Investments page's "Updated Xh ago"
freshness label was computed from as_of_date, so a same-day re-sync never
moved the label closer to "now" — it always showed hours since midnight UTC
of the as_of date, regardless of when the sync actually ran. synced_at is a
real TIMESTAMPTZ, updated on every write (including same-day re-upserts via
upsert_holding_valuation's ON CONFLICT path — see api/repos/holdings.py),
giving the freshness label something that actually reflects sync recency.
as_of_date's meaning and every "as of {date}" absolute-date display are
unchanged.
"""

from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE holding_valuations ADD COLUMN IF NOT EXISTS synced_at "
        "TIMESTAMPTZ NOT NULL DEFAULT now()"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE holding_valuations DROP COLUMN IF EXISTS synced_at")
