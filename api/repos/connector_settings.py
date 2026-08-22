"""
Repo for connector_settings — per-person encrypted credentials.

Connectors: "groww" (totp_token, totp_secret), "cams" (pan, cas_password),
"mfcentral" (pan, security_answer, and optionally bearer_token/req_id/mobile —
a Bearer JWT harvested from a WebView login, tried before the full OTP+
Playwright automation; see sync/mfcentral_sync.py).
All values are Fernet-encrypted at rest; pan is a plain identifier but we
encrypt it anyway for consistency.
"""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.crypto import decrypt, encrypt

# Keys that should NOT be returned in plaintext to the API layer
_SENSITIVE = {"totp_token", "totp_secret", "cas_password"}


async def get(session: AsyncSession, person_id: UUID, connector: str, key: str) -> str | None:
    """Return decrypted value or None."""
    r = await session.execute(
        text("SELECT value FROM connector_settings WHERE person_id=:pid AND connector=:c AND key=:k"),
        {"pid": str(person_id), "c": connector, "k": key},
    )
    row = r.fetchone()
    return decrypt(row.value) if row else None


async def get_all(session: AsyncSession, person_id: UUID, connector: str) -> dict[str, str]:
    """Return all keys for a connector, decrypted. Sensitive values are masked."""
    r = await session.execute(
        text("SELECT key, value FROM connector_settings WHERE person_id=:pid AND connector=:c"),
        {"pid": str(person_id), "c": connector},
    )
    out: dict[str, str] = {}
    for row in r.fetchall():
        val = decrypt(row.value)
        out[row.key] = "••••••••" if row.key in _SENSITIVE else val
    return out


async def set(session: AsyncSession, person_id: UUID, connector: str, key: str, value: str) -> None:
    """Upsert an encrypted value."""
    await session.execute(
        text("""
            INSERT INTO connector_settings (person_id, connector, key, value)
            VALUES (:pid, :c, :k, :v)
            ON CONFLICT (person_id, connector, key)
            DO UPDATE SET value = EXCLUDED.value, updated_at = now()
        """),
        {"pid": str(person_id), "c": connector, "k": key, "v": encrypt(value)},
    )


async def set_many(session: AsyncSession, person_id: UUID, connector: str, kvs: dict[str, str]) -> None:
    """Upsert multiple keys for a connector in one transaction."""
    for k, v in kvs.items():
        await set(session, person_id, connector, k, v)
    await session.commit()


async def delete_connector(session: AsyncSession, person_id: UUID, connector: str) -> None:
    """Remove all settings for a connector (disconnect)."""
    await session.execute(
        text("DELETE FROM connector_settings WHERE person_id=:pid AND connector=:c"),
        {"pid": str(person_id), "c": connector},
    )
    await session.commit()


async def delete_keys(session: AsyncSession, person_id: UUID, connector: str, keys: list[str]) -> None:
    """Remove specific keys for a connector, leaving the rest untouched —
    e.g. clearing a rejected mfcentral bearer_token without dropping the
    pan/security_answer the automation fallback still needs."""
    await session.execute(
        text("DELETE FROM connector_settings WHERE person_id=:pid AND connector=:c AND key = ANY(:keys)"),
        {"pid": str(person_id), "c": connector, "keys": keys},
    )
    await session.commit()


async def is_configured(session: AsyncSession, person_id: UUID, connector: str, required_keys: list[str]) -> bool:
    """True if all required_keys are present for this connector."""
    r = await session.execute(
        text("SELECT key FROM connector_settings WHERE person_id=:pid AND connector=:c AND key = ANY(:keys)"),
        {"pid": str(person_id), "c": connector, "keys": required_keys},
    )
    found = {row.key for row in r.fetchall()}
    return all(k in found for k in required_keys)
