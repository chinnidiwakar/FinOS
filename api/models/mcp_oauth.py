import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from api.core.database import Base


class McpOAuthClient(Base):
    """One row per dynamically-registered OAuth client (RFC 7591).

    client_secret is nullable but not optional to support: the vendored
    `mcp` SDK's registration handler mints one unless the client explicitly
    requests token_endpoint_auth_method="none".
    """

    __tablename__ = "mcp_oauth_clients"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    client_id: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    client_name: Mapped[str | None] = mapped_column(String)
    redirect_uris: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    token_endpoint_auth_method: Mapped[str] = mapped_column(String, nullable=False, default="none")
    client_secret: Mapped[str | None] = mapped_column(String)
    client_secret_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Space-separated, mirrors OAuthClientMetadata.scope. Found live: without
    # this, get_client() always rehydrated scope=None, so validate_scope()
    # rejected every /authorize request with invalid_scope even though
    # register_client() had correctly defaulted it to "finos:read".
    scope: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class McpOAuthGrant(Base):
    """One persistent row per issued access+refresh token pair — the
    "Connected Apps" record surfaced in Settings. Refresh exchanges rotate
    this row's token columns in place; they never insert a new row.
    """

    __tablename__ = "mcp_oauth_grants"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    client_id: Mapped[str] = mapped_column(String, ForeignKey("mcp_oauth_clients.client_id", ondelete="CASCADE"), nullable=False)
    person_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("persons.id", ondelete="CASCADE"), nullable=False)
    scopes: Mapped[str] = mapped_column(String, nullable=False)
    access_token: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    refresh_token: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    access_token_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    refresh_token_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
