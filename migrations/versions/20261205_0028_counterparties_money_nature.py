"""Counterparties + "not my money" money nature.

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-05

Adds the ability to classify a transaction as someone else's money while it sits
in (or flows through) my accounts, without touching existing rows:

  - counterparties      — one row per friend/sibling/colleague (name lives once).
  - transactions.nature — NULL = ordinary income/expense; set = "not my money".
    Values: lending, reimbursement (receivable side); custody, borrowing,
    pass_through (payable side). Balances are derived by SUM, never stored.
  - transactions.counterparty_id — nullable FK, ON DELETE SET NULL.

Analytics must exclude `nature IS NOT NULL`, so the legacy SQL views are recreated
with `AND t.nature IS NULL` added to their existing filter (column sets unchanged,
so CREATE OR REPLACE is valid). See api/services/counterparty.py and
api/models/transactions.py::MoneyNature.
"""

from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def _views(with_nature: bool) -> None:
    extra = "\n          AND t.nature IS NULL" if with_nature else ""
    extra_inner = "\n              AND t.nature IS NULL" if with_nature else ""
    op.execute(f"""
        CREATE OR REPLACE VIEW v_monthly_summary AS
        SELECT
            t.person_id,
            p.name                                     AS person_name,
            date_trunc('month', t.txn_date)::date      AS month,
            COALESCE(t.user_category, t.category)      AS category,
            SUM(t.amount)                              AS total_amount,
            COUNT(*)                                   AS txn_count
        FROM transactions t
        JOIN persons p ON p.id = t.person_id
        WHERE t.txn_type NOT IN ('transfer', 'cc_payment'){extra}
        GROUP BY
            t.person_id,
            p.name,
            date_trunc('month', t.txn_date),
            COALESCE(t.user_category, t.category)
    """)
    op.execute(f"""
        CREATE OR REPLACE VIEW v_merchant_yearly AS
        SELECT
            t.person_id,
            t.merchant_clean,
            EXTRACT(YEAR FROM t.txn_date)::int AS year,
            SUM(t.amount)                      AS total_amount,
            COUNT(*)                           AS txn_count
        FROM transactions t
        WHERE t.txn_type NOT IN ('transfer', 'cc_payment'){extra}
          AND t.merchant_clean IS NOT NULL
        GROUP BY t.person_id, t.merchant_clean, EXTRACT(YEAR FROM t.txn_date)
    """)
    op.execute(f"""
        CREATE OR REPLACE VIEW v_recurring_detected AS
        WITH monthly_merchant AS (
            SELECT
                person_id,
                merchant_clean,
                date_trunc('month', txn_date)::date AS month,
                COUNT(*)                            AS monthly_count,
                AVG(amount)                         AS avg_amount
            FROM transactions t
            WHERE t.txn_type NOT IN ('transfer', 'cc_payment'){extra_inner}
              AND t.merchant_clean IS NOT NULL
            GROUP BY person_id, merchant_clean, date_trunc('month', txn_date)
        )
        SELECT
            person_id,
            merchant_clean,
            COUNT(DISTINCT month)   AS months_seen,
            AVG(avg_amount)         AS typical_amount,
            MAX(month)              AS last_seen_month
        FROM monthly_merchant
        GROUP BY person_id, merchant_clean
        HAVING COUNT(DISTINCT month) >= 3
        ORDER BY person_id, typical_amount DESC
    """)


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS counterparties (
            id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            person_id     UUID NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
            name          VARCHAR NOT NULL,
            relationship  VARCHAR,
            created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_counterparties_person_name UNIQUE (person_id, name)
        )
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_counterparties_person_id
        ON counterparties(person_id)
    """)

    op.execute("""
        ALTER TABLE transactions
        ADD COLUMN IF NOT EXISTS nature VARCHAR,
        ADD COLUMN IF NOT EXISTS counterparty_id UUID
            REFERENCES counterparties(id) ON DELETE SET NULL
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_transactions_counterparty_id
        ON transactions(counterparty_id)
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_transactions_nature
        ON transactions(nature)
    """)

    _views(with_nature=True)


def downgrade() -> None:
    _views(with_nature=False)
    op.execute("DROP INDEX IF EXISTS ix_transactions_nature")
    op.execute("DROP INDEX IF EXISTS ix_transactions_counterparty_id")
    op.execute("""
        ALTER TABLE transactions
        DROP COLUMN IF EXISTS counterparty_id,
        DROP COLUMN IF EXISTS nature
    """)
    op.execute("DROP INDEX IF EXISTS ix_counterparties_person_id")
    op.execute("DROP TABLE IF EXISTS counterparties")
