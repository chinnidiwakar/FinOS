"""Add persons.mcp_token — read-only MCP server access.

Revision ID: 0021
Revises: 0020
Create Date: 2026-07-11

Per-person MCP bearer token (same shape as sms_ingest_token, migration 0012):
a local/remote MCP server authenticates as `Authorization: Bearer <mcp_token>`
and the token alone resolves the person — no separate X-Person-ID header, so a
leaked token can't be used to impersonate a different person the way the
legacy global api_key + X-Person-ID combo can. Minted lazily, no backfill.

Every request authenticated this way is logged to the existing (previously
unused) `audit_events` table via api/repos/audit.py, so an unexpected tool
call is visible — no new table needed for that.
"""

from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE persons
        ADD COLUMN IF NOT EXISTS mcp_token VARCHAR
    """)
    op.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS ix_persons_mcp_token
        ON persons(mcp_token)
        WHERE mcp_token IS NOT NULL
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_persons_mcp_token")
    op.execute("ALTER TABLE persons DROP COLUMN IF EXISTS mcp_token")
