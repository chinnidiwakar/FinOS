"""
Session management via Redis.

Session data: {person_id, created_at, last_active}
- person_id : who logged in
- Idle timeout: 24 hours sliding
- Absolute timeout: 30 days
"""

import json
import secrets
from datetime import datetime, timezone
from uuid import UUID

IDLE_SECONDS     = 24 * 3600        # 24 hours idle
ABSOLUTE_SECONDS = 30 * 24 * 3600  # 30 days absolute
COOKIE_NAME      = "finos_session"


def _key(token: str) -> str:
    return f"finos:session:{token}"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def create_session(redis, person_id: UUID) -> str:
    token = secrets.token_urlsafe(32)
    now   = _now()
    await redis.setex(
        _key(token),
        ABSOLUTE_SECONDS,
        json.dumps({"person_id": str(person_id), "created_at": now, "last_active": now}),
    )
    return token


async def validate_session(redis, token: str) -> UUID | None:
    """Return the person_id for this session, or None if invalid/expired."""
    raw = await redis.get(_key(token))
    if not raw:
        return None

    data = json.loads(raw)
    now  = datetime.now(timezone.utc)

    last_active = datetime.fromisoformat(data["last_active"])
    if (now - last_active).total_seconds() > IDLE_SECONDS:
        await redis.delete(_key(token))
        return None

    created_at = datetime.fromisoformat(data["created_at"])
    if (now - created_at).total_seconds() > ABSOLUTE_SECONDS:
        await redis.delete(_key(token))
        return None

    # Slide last_active
    data["last_active"] = _now()
    ttl = await redis.ttl(_key(token))
    if ttl > 0:
        await redis.setex(_key(token), ttl, json.dumps(data))

    return UUID(data["person_id"])


async def invalidate_session(redis, token: str) -> None:
    await redis.delete(_key(token))
