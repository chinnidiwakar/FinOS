"""Backend-configurable SMS sender allowlist

Revision ID: 0027
Revises: 0026
Create Date: 2026-08-11

Android's SmsReceiver.kt used to hardcode which SMS senders get forwarded for
ingestion (MONITORED_SENDERS — 4 bank substrings), so adding a new sender (a
wallet provider, a new bank) required an app code change + release.

sms_sender_rules moves that allowlist server-side: Android fetches the active
list via GET /v1/ingest/sms/senders instead. Seeds the 4 existing hardcoded
bank patterns (so cutover doesn't regress today's SMS ingestion) plus the 3
wallet patterns discovered this session (Pluxee, Amazon Pay Balance via
Juspay, Airtel Wallet) for every person that exists today.
"""

from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

_SEED_RULES = [
    ("hdfcbk", "HDFC Bank", "bank"),
    ("axisbk", "Axis Bank", "bank"),
    ("icicibk", "ICICI Bank", "bank"),
    ("kotakb", "Kotak Mahindra Bank", "bank"),
    ("pluxee", "Pluxee", "wallet"),
    ("juspay", "Amazon Pay", "wallet"),
    ("airbnk", "Airtel", "wallet"),
]


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS sms_sender_rules (
            id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            person_id       UUID NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
            sender_pattern  TEXT NOT NULL,
            provider        TEXT NOT NULL,
            kind            TEXT NOT NULL CHECK (kind IN ('bank', 'wallet')),
            is_active       BOOLEAN NOT NULL DEFAULT true,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (person_id, sender_pattern)
        )
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_sms_sender_rules_person_id
        ON sms_sender_rules(person_id)
    """)

    values_sql = ", ".join(
        f"('{pattern}', '{provider}', '{kind}')" for pattern, provider, kind in _SEED_RULES
    )
    op.execute(f"""
        INSERT INTO sms_sender_rules (person_id, sender_pattern, provider, kind)
        SELECT p.id, v.pattern, v.provider, v.kind
        FROM persons p
        CROSS JOIN (VALUES {values_sql}) AS v(pattern, provider, kind)
        ON CONFLICT (person_id, sender_pattern) DO NOTHING
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS sms_sender_rules")
