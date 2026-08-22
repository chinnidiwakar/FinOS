import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.mcp_oauth import McpOAuthClient, McpOAuthGrant


GrantWithClientName = tuple[McpOAuthGrant, str | None]


def _new_token() -> str:
    """A fresh opaque bearer token (~256 bits, URL-safe) — same shape as
    persons.mcp_token/sms_ingest_token (api/repos/persons.py)."""
    return secrets.token_urlsafe(32)


# ── OAuth clients (RFC 7591 dynamic registration) ────────────────────────────


async def create_client(
    session: AsyncSession,
    *,
    client_id: str,
    client_name: str | None,
    redirect_uris: list[str],
    token_endpoint_auth_method: str,
    client_secret: str | None = None,
    client_secret_expires_at: datetime | None = None,
    scope: str | None = None,
) -> McpOAuthClient:
    client = McpOAuthClient(
        id=uuid.uuid4(),
        client_id=client_id,
        client_name=client_name,
        redirect_uris=redirect_uris,
        token_endpoint_auth_method=token_endpoint_auth_method,
        client_secret=client_secret,
        client_secret_expires_at=client_secret_expires_at,
        scope=scope,
    )
    session.add(client)
    await session.commit()
    await session.refresh(client)
    return client


async def get_client_by_client_id(session: AsyncSession, client_id: str) -> McpOAuthClient | None:
    result = await session.execute(select(McpOAuthClient).where(McpOAuthClient.client_id == client_id))
    return result.scalar_one_or_none()


# ── OAuth grants (persistent "Connected Apps" record) ────────────────────────


async def create_grant(
    session: AsyncSession,
    *,
    client_id: str,
    person_id: uuid.UUID,
    scopes: str,
    access_token_ttl: timedelta,
    refresh_token_ttl: timedelta,
) -> McpOAuthGrant:
    now = datetime.now(UTC)
    grant = McpOAuthGrant(
        id=uuid.uuid4(),
        client_id=client_id,
        person_id=person_id,
        scopes=scopes,
        access_token=_new_token(),
        refresh_token=_new_token(),
        access_token_expires_at=now + access_token_ttl,
        refresh_token_expires_at=now + refresh_token_ttl,
    )
    session.add(grant)
    await session.commit()
    await session.refresh(grant)
    return grant


async def get_grant_by_access_token(session: AsyncSession, token: str) -> McpOAuthGrant | None:
    if not token:
        return None
    result = await session.execute(select(McpOAuthGrant).where(McpOAuthGrant.access_token == token))
    return result.scalar_one_or_none()


async def get_grant_by_refresh_token(session: AsyncSession, token: str) -> McpOAuthGrant | None:
    if not token:
        return None
    result = await session.execute(select(McpOAuthGrant).where(McpOAuthGrant.refresh_token == token))
    return result.scalar_one_or_none()


async def rotate_grant_tokens(
    session: AsyncSession,
    grant: McpOAuthGrant,
    *,
    access_token_ttl: timedelta,
    refresh_token_ttl: timedelta,
) -> McpOAuthGrant:
    """Mutate the existing grant row's tokens in place — a refresh exchange
    must not insert a new row, or Settings → Connected Apps would accumulate
    a duplicate entry per silent token refresh."""
    now = datetime.now(UTC)
    grant.access_token = _new_token()
    grant.refresh_token = _new_token()
    grant.access_token_expires_at = now + access_token_ttl
    grant.refresh_token_expires_at = now + refresh_token_ttl
    await session.commit()
    await session.refresh(grant)
    return grant


async def touch_last_used(session: AsyncSession, grant: McpOAuthGrant) -> None:
    grant.last_used_at = datetime.now(UTC)
    await session.commit()


async def revoke_grant(session: AsyncSession, grant: McpOAuthGrant) -> None:
    grant.revoked_at = datetime.now(UTC)
    await session.commit()


async def list_grants_for_person(session: AsyncSession, person_id: uuid.UUID) -> list[McpOAuthGrant]:
    result = await session.execute(
        select(McpOAuthGrant)
        .where(McpOAuthGrant.person_id == person_id)
        .order_by(McpOAuthGrant.created_at.desc())
    )
    return list(result.scalars())


async def list_grants_with_client_name_for_person(
    session: AsyncSession, person_id: uuid.UUID
) -> list[GrantWithClientName]:
    """Settings → Connected Apps needs the client's display name, which lives
    on mcp_oauth_clients, not the grant row itself."""
    result = await session.execute(
        select(McpOAuthGrant, McpOAuthClient.client_name)
        .join(McpOAuthClient, McpOAuthClient.client_id == McpOAuthGrant.client_id)
        .where(McpOAuthGrant.person_id == person_id)
        .order_by(McpOAuthGrant.created_at.desc())
    )
    return [(grant, client_name) for grant, client_name in result.all()]


async def get_grant_by_id_for_person(
    session: AsyncSession, grant_id: uuid.UUID, person_id: uuid.UUID
) -> McpOAuthGrant | None:
    """Ownership-scoped lookup for the Settings revoke action — never trust a
    grant id alone (Never-break #4: every query must filter by person_id)."""
    result = await session.execute(
        select(McpOAuthGrant).where(McpOAuthGrant.id == grant_id, McpOAuthGrant.person_id == person_id)
    )
    return result.scalar_one_or_none()
