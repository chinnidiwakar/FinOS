"""Add bills table for upcoming/overdue payment reminders

Revision ID: 0014
Revises: 0013
Create Date: 2026-06-14

Stores upcoming payment obligations (CC statements, utility bills,
subscriptions). Status (due_soon / overdue / paid) is computed on read from
due_date vs. today — not stored — so no nightly mutation is needed.

Source A (cc_statement) is populated by the email/browser statement parsers
via api/repos/bills.upsert_bill(). Further sources (recurring, manual) follow
in the bills-reminder-engine implementation.
"""

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS bills (
            id               UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
            person_id        UUID        NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
            kind             VARCHAR     NOT NULL,
            biller           VARCHAR     NOT NULL,
            account_id       UUID        REFERENCES holdings(id) ON DELETE SET NULL,
            amount_due       NUMERIC(18,4) NOT NULL,
            min_due          NUMERIC(18,4),
            due_date         DATE        NOT NULL,
            statement_period VARCHAR,
            status           VARCHAR     NOT NULL DEFAULT 'open',
            source           VARCHAR     NOT NULL DEFAULT 'email',
            source_ref       VARCHAR,
            paid_txn_id      UUID        REFERENCES transactions(id) ON DELETE SET NULL,
            paid_at          TIMESTAMPTZ,
            created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_bill_person_kind_biller_due
                UNIQUE (person_id, kind, biller, due_date)
        )
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_bills_person_status
            ON bills(person_id, status, due_date)
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_bills_person_status")
    op.execute("DROP TABLE IF EXISTS bills")
