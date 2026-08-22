"""core schema — initial

Revision ID: 0001
Revises:
Create Date: 2026-05-28

Tables: persons, holdings, holding_valuations, holding_flows, merchants,
        category_rules, transactions, transaction_splits, audit_events
Views:  v_transactions_flat, v_monthly_summary, v_merchant_yearly,
        v_net_worth_daily
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── Extensions ───────────────────────────────────────────────────────────
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")

    # ── txn_type enum ────────────────────────────────────────────────────────
    # Values are load-bearing — analytics MUST filter out transfer+cc_payment
    # to avoid double-counting. See CLAUDE.md §5.
    op.execute("""
        CREATE TYPE txn_type AS ENUM (
            'standard',
            'transfer',
            'cc_payment',
            'loan_payment',
            'refund',
            'investment'
        )
    """)

    # ── persons ───────────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE persons (
            id          UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
            name        TEXT        NOT NULL,
            email       TEXT        UNIQUE,
            created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)

    # ── holdings ──────────────────────────────────────────────────────────────
    # Unified: bank accounts, credit cards, MFs, stocks, PPF, FDs, etc.
    # holding_type is free-form text — new instrument types need no migration.
    # metadata JSONB is the extensibility hook — never add columns for new types.
    op.execute("""
        CREATE TABLE holdings (
            id           UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
            person_id    UUID        NOT NULL REFERENCES persons(id),
            holding_type TEXT        NOT NULL,
            nickname     TEXT        NOT NULL,
            institution  TEXT,
            currency     CHAR(3)     NOT NULL DEFAULT 'INR',
            is_asset     BOOLEAN     NOT NULL,
            is_active    BOOLEAN     NOT NULL DEFAULT true,
            metadata     JSONB       NOT NULL DEFAULT '{}',
            created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX ix_holdings_person_id   ON holdings(person_id)")
    op.execute("CREATE INDEX ix_holdings_holding_type ON holdings(holding_type)")

    # ── holding_valuations ────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE holding_valuations (
            id          UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
            holding_id  UUID        NOT NULL REFERENCES holdings(id),
            as_of_date  DATE        NOT NULL,
            value       NUMERIC(18,4) NOT NULL,
            quantity    NUMERIC(24,8),
            unit_price  NUMERIC(18,4),
            source      TEXT        NOT NULL,
            raw_payload JSONB,
            created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (holding_id, as_of_date)
        )
    """)
    op.execute("CREATE INDEX ix_holding_valuations_holding_id  ON holding_valuations(holding_id)")
    op.execute("CREATE INDEX ix_holding_valuations_as_of_date  ON holding_valuations(as_of_date)")

    # ── holding_flows (no FK to transactions yet — created after) ─────────────
    op.execute("""
        CREATE TABLE holding_flows (
            id                    UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
            holding_id            UUID        NOT NULL REFERENCES holdings(id),
            flow_date             DATE        NOT NULL,
            amount                NUMERIC(18,4) NOT NULL,
            flow_type             TEXT        NOT NULL,
            linked_transaction_id UUID,
            notes                 TEXT,
            created_at            TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX ix_holding_flows_holding_id ON holding_flows(holding_id)")
    op.execute("CREATE INDEX ix_holding_flows_flow_date  ON holding_flows(flow_date)")

    # ── merchants ─────────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE merchants (
            id                 UUID    PRIMARY KEY DEFAULT gen_random_uuid(),
            canonical_name     TEXT    UNIQUE NOT NULL,
            default_category   TEXT,
            default_subcategory TEXT,
            aliases            TEXT[]  NOT NULL DEFAULT '{}',
            logo_url           TEXT,
            created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)

    # ── category_rules ────────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE category_rules (
            id            UUID    PRIMARY KEY DEFAULT gen_random_uuid(),
            pattern       TEXT    NOT NULL,
            pattern_type  TEXT    NOT NULL CHECK (pattern_type IN ('regex', 'contains', 'exact')),
            merchant_clean TEXT,
            category      TEXT    NOT NULL,
            subcategory   TEXT,
            priority      INTEGER NOT NULL DEFAULT 0,
            is_active     BOOLEAN NOT NULL DEFAULT true,
            created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX ix_category_rules_priority  ON category_rules(priority DESC)")
    op.execute("CREATE INDEX ix_category_rules_is_active ON category_rules(is_active)")

    # ── transactions ──────────────────────────────────────────────────────────
    # person_id is denormalized here for query perf and future RLS.
    # source_row_hash = sha256(account_id|txn_date|amount|description_raw) —
    # makes re-ingestion idempotent; always conflict-on-duplicate at insert.
    # user_category is sacred: auto-categorization must NEVER overwrite it.
    op.execute("""
        CREATE TABLE transactions (
            id               UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
            account_id       UUID        NOT NULL REFERENCES holdings(id),
            person_id        UUID        NOT NULL REFERENCES persons(id),
            txn_date         DATE        NOT NULL,
            amount           NUMERIC(18,4) NOT NULL,
            txn_type         txn_type    NOT NULL,
            description_raw  TEXT        NOT NULL,
            merchant_clean   TEXT,
            merchant_id      UUID        REFERENCES merchants(id),
            category         TEXT,
            user_category    TEXT,
            subcategory      TEXT,
            user_subcategory TEXT,
            notes            TEXT,
            source_row_hash  TEXT        UNIQUE NOT NULL,
            is_pending       BOOLEAN     NOT NULL DEFAULT false,
            created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX ix_transactions_person_date   ON transactions(person_id, txn_date DESC)")
    op.execute("CREATE INDEX ix_transactions_account_id    ON transactions(account_id)")
    op.execute("CREATE INDEX ix_transactions_txn_type      ON transactions(txn_type)")
    op.execute("CREATE INDEX ix_transactions_category      ON transactions(category)")
    op.execute("CREATE INDEX ix_transactions_merchant_clean ON transactions(merchant_clean)")

    # ── Add FK from holding_flows → transactions (now that transactions exists) ──
    op.execute("""
        ALTER TABLE holding_flows
            ADD CONSTRAINT fk_holding_flows_transaction
            FOREIGN KEY (linked_transaction_id) REFERENCES transactions(id)
    """)

    # ── transaction_splits ────────────────────────────────────────────────────
    op.execute("""
        CREATE TABLE transaction_splits (
            id             UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
            transaction_id UUID        NOT NULL REFERENCES transactions(id),
            amount         NUMERIC(18,4) NOT NULL,
            category       TEXT        NOT NULL,
            subcategory    TEXT,
            notes          TEXT,
            created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX ix_transaction_splits_txn_id ON transaction_splits(transaction_id)")

    # ── audit_events (append-only) ────────────────────────────────────────────
    op.execute("""
        CREATE TABLE audit_events (
            id          UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
            event_type  TEXT        NOT NULL,
            entity_type TEXT        NOT NULL,
            entity_id   UUID,
            person_id   UUID,
            actor       TEXT        NOT NULL,
            payload     JSONB       NOT NULL DEFAULT '{}',
            created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX ix_audit_events_entity     ON audit_events(entity_type, entity_id)")
    op.execute("CREATE INDEX ix_audit_events_person_id  ON audit_events(person_id)")
    op.execute("CREATE INDEX ix_audit_events_created_at ON audit_events(created_at DESC)")

    # ── Analytical views ──────────────────────────────────────────────────────

    # Flat denormalized view: joined txn + account + person + effective category.
    # effective_category = user_category if set, else auto category.
    op.execute("""
        CREATE VIEW v_transactions_flat AS
        SELECT
            t.id,
            t.person_id,
            p.name                                    AS person_name,
            t.account_id,
            h.nickname                                AS account_nickname,
            h.holding_type,
            h.institution,
            t.txn_date,
            t.amount,
            t.txn_type,
            t.description_raw,
            t.merchant_clean,
            COALESCE(t.user_category, t.category)     AS effective_category,
            t.category                                AS auto_category,
            t.user_category,
            COALESCE(t.user_subcategory, t.subcategory) AS effective_subcategory,
            t.source_row_hash,
            t.is_pending,
            t.created_at
        FROM transactions t
        JOIN holdings h ON h.id = t.account_id
        JOIN persons  p ON p.id = t.person_id
    """)

    # Monthly spend by person × month × category.
    # Excludes transfer + cc_payment to avoid double-counting.
    op.execute("""
        CREATE VIEW v_monthly_summary AS
        SELECT
            t.person_id,
            p.name                                     AS person_name,
            date_trunc('month', t.txn_date)::date      AS month,
            COALESCE(t.user_category, t.category)      AS category,
            SUM(t.amount)                              AS total_amount,
            COUNT(*)                                   AS txn_count
        FROM transactions t
        JOIN persons p ON p.id = t.person_id
        WHERE t.txn_type NOT IN ('transfer', 'cc_payment')
        GROUP BY
            t.person_id,
            p.name,
            date_trunc('month', t.txn_date),
            COALESCE(t.user_category, t.category)
    """)

    # Merchant spend by person × merchant × year.
    op.execute("""
        CREATE VIEW v_merchant_yearly AS
        SELECT
            t.person_id,
            t.merchant_clean,
            EXTRACT(YEAR FROM t.txn_date)::int AS year,
            SUM(t.amount)                      AS total_amount,
            COUNT(*)                           AS txn_count
        FROM transactions t
        WHERE t.txn_type NOT IN ('transfer', 'cc_payment')
          AND t.merchant_clean IS NOT NULL
        GROUP BY t.person_id, t.merchant_clean, EXTRACT(YEAR FROM t.txn_date)
    """)

    # Latest known net worth per person (most recent valuation per active holding).
    op.execute("""
        CREATE VIEW v_net_worth_daily AS
        WITH latest_per_holding AS (
            SELECT DISTINCT ON (holding_id)
                holding_id,
                as_of_date,
                value
            FROM holding_valuations
            ORDER BY holding_id, as_of_date DESC
        )
        SELECT
            h.person_id,
            p.name                                                      AS person_name,
            SUM(CASE WHEN h.is_asset THEN v.value ELSE 0 END)          AS total_assets,
            SUM(CASE WHEN NOT h.is_asset THEN v.value ELSE 0 END)      AS total_liabilities,
            SUM(CASE WHEN h.is_asset THEN v.value ELSE -v.value END)   AS net_worth,
            MAX(v.as_of_date)                                          AS as_of_date
        FROM latest_per_holding v
        JOIN holdings h ON h.id = v.holding_id
        JOIN persons  p ON p.id = h.person_id
        WHERE h.is_active = true
        GROUP BY h.person_id, p.name
    """)


    # Recurring / subscription detection: merchants that appear in 3+ distinct months.
    # Rough signal — refine with amount variance analysis in a later migration.
    op.execute("""
        CREATE VIEW v_recurring_detected AS
        WITH monthly_merchant AS (
            SELECT
                person_id,
                merchant_clean,
                date_trunc('month', txn_date)::date AS month,
                COUNT(*)                            AS monthly_count,
                AVG(amount)                         AS avg_amount
            FROM transactions
            WHERE txn_type NOT IN ('transfer', 'cc_payment')
              AND merchant_clean IS NOT NULL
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


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS v_recurring_detected")
    op.execute("DROP VIEW IF EXISTS v_net_worth_daily")
    op.execute("DROP VIEW IF EXISTS v_merchant_yearly")
    op.execute("DROP VIEW IF EXISTS v_monthly_summary")
    op.execute("DROP VIEW IF EXISTS v_transactions_flat")

    op.execute("DROP TABLE IF EXISTS audit_events")
    op.execute("DROP TABLE IF EXISTS transaction_splits")
    op.execute("ALTER TABLE holding_flows DROP CONSTRAINT IF EXISTS fk_holding_flows_transaction")
    op.execute("DROP TABLE IF EXISTS transactions")
    op.execute("DROP TABLE IF EXISTS category_rules")
    op.execute("DROP TABLE IF EXISTS merchants")
    op.execute("DROP TABLE IF EXISTS holding_flows")
    op.execute("DROP TABLE IF EXISTS holding_valuations")
    op.execute("DROP TABLE IF EXISTS holdings")
    op.execute("DROP TABLE IF EXISTS persons")

    op.execute("DROP TYPE IF EXISTS txn_type")
    op.execute("DROP EXTENSION IF EXISTS pgcrypto")
