"""Add recurring_series table for persisted recurring-transaction detection

Revision ID: 0015
Revises: 0014
Create Date: 2026-06-19

Persists the output of recurring detection so it accumulates over time and
carries a confidence tier + lifecycle status. Replaces the previous stateless
recompute-on-read model that produced no durable data.

status lifecycle (persisted):
  active     — detector confident OR LLM-confirmed → surfaced + materialized to bills
  candidate  — uncertain, awaiting human review (LLM unsure or no LLM available)
  confirmed  — user said "yes, recurring"  (sticky; detection refreshes metrics only)
  rejected   — user said "not recurring"   (sticky)
  dismissed  — hidden (user dismissed, or LLM judged one-off) (sticky)
"""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS recurring_series (
            id                 UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
            person_id          UUID        NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
            merchant_key       VARCHAR     NOT NULL,
            merchant_label     VARCHAR     NOT NULL,
            kind               VARCHAR     NOT NULL,
            cadence            VARCHAR     NOT NULL,
            confidence         VARCHAR     NOT NULL,
            status             VARCHAR     NOT NULL DEFAULT 'active',
            typical_amount     NUMERIC(18,4) NOT NULL,
            amount_varies      BOOLEAN     NOT NULL DEFAULT false,
            occurrences        INTEGER     NOT NULL DEFAULT 0,
            months_seen        INTEGER     NOT NULL DEFAULT 0,
            median_gap_days    INTEGER,
            first_seen         DATE,
            last_seen          DATE,
            next_expected      DATE,
            suggested_category VARCHAR,
            llm_verdict        VARCHAR,
            llm_reason         VARCHAR,
            last_detected_at   TIMESTAMPTZ,
            created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_recurring_person_key UNIQUE (person_id, merchant_key)
        )
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_recurring_person_status
            ON recurring_series(person_id, status)
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_recurring_person_status")
    op.execute("DROP TABLE IF EXISTS recurring_series")
