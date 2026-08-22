"""Add bill_digests table caching the daily LLM-composed bills digest

Revision ID: 0016
Revises: 0015
Create Date: 2026-06-20

One row per person holding the most recent LLM-composed digest sentence
(e.g. "3 bills due this week, Airtel is 40% higher than usual"). Computed
once daily by run_bills_job (api/services/bills.py::bill_digest) right
after reconcile_bills, never per-request — keeps LLM calls to one/day/person.
"""

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS bill_digests (
            person_id   UUID        PRIMARY KEY REFERENCES persons(id) ON DELETE CASCADE,
            digest_date DATE        NOT NULL,
            text        VARCHAR     NOT NULL,
            created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS bill_digests")
