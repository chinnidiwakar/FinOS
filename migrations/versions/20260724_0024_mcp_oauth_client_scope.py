"""Add mcp_oauth_clients.scope — was never persisted, broke every /authorize.

Revision ID: 0024
Revises: 0023
Create Date: 2026-07-24

Found live minutes after Phase 1's first deploy: register_client() correctly
defaults an unspecified client scope to "finos:read"
(ClientRegistrationOptions.default_scopes), but that value was never
written to mcp_oauth_clients — get_client() always rehydrated
scope=None, so the SDK's own OAuthClientMetadata.validate_scope() rejected
every subsequent /authorize request with invalid_scope, even for a client
that had just registered successfully seconds earlier. This column closes
that gap; existing rows (registered before this fix shipped) get NULL and
must re-register to pick up a working client.
"""

from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE mcp_oauth_clients
        ADD COLUMN IF NOT EXISTS scope VARCHAR
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE mcp_oauth_clients DROP COLUMN IF EXISTS scope")
