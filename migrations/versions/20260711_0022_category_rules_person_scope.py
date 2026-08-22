"""Person-scope + provenance + hit tracking for category_rules.

Revision ID: 0022
Revises: 0021
Create Date: 2026-07-11

Unblocks self-learning categorization: category_rules was global with no
owner, so a rule learned from one person's corrections could never be added
without silently applying to every other person too. Adds:

  - person_id (nullable UUID FK)  — NULL = global seed rule (the shipped set,
    unchanged); set = a personal rule (user-added or auto-learned).
  - source ('seed' | 'user' | 'learned') — provenance, shown in the UI and
    used to distinguish auto-learned suggestions from rules a person wrote
    themselves.
  - hit_count / last_matched_at — bumped by the rule engine on every match,
    so a rule that silently stops matching anything (the exact "GUP TA"
    typo class found in prod on 2026-07-11) becomes visible instead of
    failing silently forever.

No backfill needed: all existing rows keep person_id=NULL, source='seed'
(the column defaults), which is exactly what they are.
"""

from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE category_rules
        ADD COLUMN IF NOT EXISTS person_id UUID REFERENCES persons(id),
        ADD COLUMN IF NOT EXISTS source VARCHAR NOT NULL DEFAULT 'seed',
        ADD COLUMN IF NOT EXISTS hit_count INTEGER NOT NULL DEFAULT 0,
        ADD COLUMN IF NOT EXISTS last_matched_at TIMESTAMPTZ
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_category_rules_person_id
        ON category_rules(person_id)
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_category_rules_person_id")
    op.execute("""
        ALTER TABLE category_rules
        DROP COLUMN IF EXISTS person_id,
        DROP COLUMN IF EXISTS source,
        DROP COLUMN IF EXISTS hit_count,
        DROP COLUMN IF EXISTS last_matched_at
    """)
