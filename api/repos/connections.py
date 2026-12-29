"""
Connection repository — the single enforcement point for person_id scoping on
external service connections (CLAUDE.md rule 4).

Token columns (access_token / refresh_token) are Fernet-encrypted at rest. This
module is the boundary: callers pass/receive plaintext tokens; encryption and
decryption happen here.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.crypto import decrypt, encrypt
from api.models.connections import Connection


async def list_for_person(session: AsyncSession, person_id: UUID) -> list[Connection]:
    res = await session.execute(
        select(Connection).where(Connection.person_id == person_id).order_by(Connection.created_at)
    )
    return list(res.scalars())


async def get(session: AsyncSession, person_id: UUID, connection_id: UUID) -> Connection | None:
    res = await session.execute(
        select(Connection).where(
            Connection.id == connection_id,
            Connection.person_id == person_id,
        )
    )
    return res.scalar_one_or_none()


async def list_active_by_provider(session: AsyncSession, provider: str) -> list[Connection]:
    """All auto-syncing, active connections for a provider — used by the ingest job
    across every profile. NOT person-scoped by design (it iterates all people)."""
    res = await session.execute(
        select(Connection).where(
            Connection.provider == provider,
            Connection.status == "active",
            Connection.auto_sync.is_(True),
        )
    )
    return list(res.scalars())


async def upsert(
    session: AsyncSession,
    *,
    person_id: UUID,
    provider: str,
    external_account: str | None,
    refresh_token: str,
    access_token: str | None = None,
    token_expires_at: datetime | None = None,
    scopes: str | None = None,
) -> Connection:
    """
    Create or update a connection for (person, provider, external_account).
    Tokens are encrypted here. Re-connecting refreshes tokens and re-activates.
    """
    res = await session.execute(
        select(Connection).where(
            Connection.person_id == person_id,
            Connection.provider == provider,
            Connection.external_account == external_account,
        )
    )
    conn = res.scalar_one_or_none()
    if conn is None:
        conn = Connection(person_id=person_id, provider=provider, external_account=external_account)
        session.add(conn)

    conn.refresh_token = encrypt(refresh_token)
    conn.access_token = encrypt(access_token) if access_token else None
    conn.token_expires_at = token_expires_at
    conn.scopes = scopes
    conn.status = "active"
    conn.last_error = None
    await session.commit()
    await session.refresh(conn)
    return conn


async def update_refresh_token(
    session: AsyncSession,
    person_id: UUID,
    connection_id: UUID,
    refresh_token: str,
) -> Connection | None:
    """Persist a rotated refresh token without clobbering access token/status."""
    conn = await get(session, person_id, connection_id)
    if conn is None:
        return None
    conn.refresh_token = encrypt(refresh_token)
    await session.commit()
    await session.refresh(conn)
    return conn


async def set_auto_sync(
    session: AsyncSession, person_id: UUID, connection_id: UUID, enabled: bool
) -> Connection | None:
    conn = await get(session, person_id, connection_id)
    if conn is None:
        return None
    conn.auto_sync = enabled
    await session.commit()
    await session.refresh(conn)
    return conn


async def set_status(
    session: AsyncSession,
    connection: Connection,
    *,
    status: str | None = None,
    last_error: str | None = None,
    last_synced_at: datetime | None = None,
) -> None:
    if status is not None:
        connection.status = status
    connection.last_error = last_error
    if last_synced_at is not None:
        connection.last_synced_at = last_synced_at
    await session.commit()


async def delete(session: AsyncSession, person_id: UUID, connection_id: UUID) -> Connection | None:
    """Delete and return the row (caller may need its refresh token to revoke)."""
    conn = await get(session, person_id, connection_id)
    if conn is None:
        return None
    await session.delete(conn)
    await session.commit()
    return conn


# ── Token access (decryption) ──────────────────────────────────────────────────

def refresh_token_of(connection: Connection) -> str:
    return decrypt(connection.refresh_token)


def access_token_of(connection: Connection) -> str | None:
    return decrypt(connection.access_token) if connection.access_token else None
