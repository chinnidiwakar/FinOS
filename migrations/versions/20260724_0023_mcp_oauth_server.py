"""Add mcp_oauth_clients + mcp_oauth_grants — remote MCP OAuth server.

Revision ID: 0023
Revises: 0022
Create Date: 2026-07-24

Phase 1 of docs/plans/mcp-server.md: lets claude.ai register FinOS as a
remote custom MCP connector via OAuth 2.1 (dynamic client registration +
PKCE), instead of only the Phase 0 local stdio server (persons.mcp_token,
migration 0021). The two credentials are deliberately independent — an
OAuth grant issued here is exchanged for that person's mcp_token behind the
scenes at tool-call time (see api/mcp/oauth_provider.py), so revoking a
claude.ai connection here never force-rotates the person's local Claude
Code token, and vice versa.

mcp_oauth_clients: one row per dynamically-registered OAuth client
(RFC 7591). client_secret/client_secret_expires_at are nullable but must
exist regardless of whether FinOS ever intends to use them: the vendored
`mcp` SDK's registration handler defaults an unspecified
token_endpoint_auth_method to "client_secret_post" and mints a secret
unless the registering client explicitly asks for "none" — that's SDK code
this app doesn't control.

mcp_oauth_grants: one persistent row per issued access+refresh token pair
("Connected Apps" in Settings). Short-lived authorization codes are NOT
stored here — they live in Redis (finos:mcp_oauth_code:*, ~120s TTL) since
they're single-use and don't need to survive being looked up once. Refresh
exchanges rotate this row's token columns in place rather than inserting a
new row, so the Connected Apps list reflects one entry per real connection.
"""

from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS mcp_oauth_clients (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            client_id TEXT NOT NULL,
            client_name TEXT,
            redirect_uris JSONB NOT NULL,
            token_endpoint_auth_method TEXT NOT NULL DEFAULT 'none',
            client_secret TEXT,
            client_secret_expires_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS ix_mcp_oauth_clients_client_id
        ON mcp_oauth_clients(client_id)
    """)

    op.execute("""
        CREATE TABLE IF NOT EXISTS mcp_oauth_grants (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            client_id TEXT NOT NULL REFERENCES mcp_oauth_clients(client_id) ON DELETE CASCADE,
            person_id UUID NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
            scopes TEXT NOT NULL,
            access_token TEXT NOT NULL,
            refresh_token TEXT NOT NULL,
            access_token_expires_at TIMESTAMPTZ NOT NULL,
            refresh_token_expires_at TIMESTAMPTZ NOT NULL,
            revoked_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            last_used_at TIMESTAMPTZ
        )
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_mcp_oauth_grants_person_id
        ON mcp_oauth_grants(person_id)
    """)
    op.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS ix_mcp_oauth_grants_access_token
        ON mcp_oauth_grants(access_token)
    """)
    op.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS ix_mcp_oauth_grants_refresh_token
        ON mcp_oauth_grants(refresh_token)
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS mcp_oauth_grants")
    op.execute("DROP TABLE IF EXISTS mcp_oauth_clients")
