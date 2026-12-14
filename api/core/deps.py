"""
FastAPI dependency injectors.

Auth priority for get_person_id:
  1. finos_session cookie              → validated against Redis (web app)
  2. Authorization: Bearer <mcp_token> → per-person MCP token (agents); the
     token alone resolves the person, logged to audit_events
  3. RAISES 401  — no unauthenticated fallback
"""

from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.database import get_db
from api.core.session import COOKIE_NAME, validate_session


async def _is_person_active(db: AsyncSession, person_id: UUID) -> bool:
    from api.models.persons import Person
    result = await db.execute(select(Person.is_active).where(Person.id == person_id))
    active = result.scalar_one_or_none()
    return bool(active)


async def get_person_id(
    request: Request,
    db: AsyncSession = Depends(get_db),
    authorization: str | None = Header(default=None),
) -> UUID:
    # ── 1. Session cookie (web app, browser) ──────────────────────────────────
    session_token = request.cookies.get(COOKIE_NAME)
    if session_token:
        try:
            from api.core.redis import get_redis
            redis = await get_redis()
            pid   = await validate_session(redis, session_token)
            if pid:
                if not await _is_person_active(db, pid):
                    raise HTTPException(status_code=403, detail="Account disabled")
                return pid
        except HTTPException:
            raise
        except Exception:
            pass   # Redis unavailable — fall through to MCP token check

    scheme, _, token = (authorization or "").partition(" ")
    is_bearer = scheme.lower() == "bearer" and bool(token)

    # ── 2. Bearer MCP token (agents) — token alone resolves the person ────────
    if is_bearer:
        from api.repos import persons as persons_repo
        person = await persons_repo.get_by_mcp_token(db, token)
        if person:
            if not person.is_active:
                raise HTTPException(status_code=403, detail="Account disabled")
            if request.method not in ("GET", "HEAD", "OPTIONS"):
                raise HTTPException(status_code=403, detail="MCP tokens are read-only")
            from api.repos.audit import log_mcp_call
            await log_mcp_call(db, person.id, request.method, request.url.path)
            return person.id

    # ── 3. No valid auth → 401 ────────────────────────────────────────────────
    raise HTTPException(
        status_code=401,
        detail="Authentication required",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def _require_admin_dep(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Dependency: resolves the current Person and enforces admin role."""
    from api.models.persons import Person

    session_token = request.cookies.get(COOKIE_NAME)
    if not session_token:
        raise HTTPException(status_code=401, detail="Authentication required")
    try:
        from api.core.redis import get_redis
        redis = await get_redis()
        pid   = await validate_session(redis, session_token)
    except Exception:
        raise HTTPException(status_code=401, detail="Authentication required")
    if not pid:
        raise HTTPException(status_code=401, detail="Session expired")

    result = await db.execute(select(Person).where(Person.id == pid))
    person = result.scalar_one_or_none()
    if not person or not person.is_active or person.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return person


DB       = Annotated[AsyncSession, Depends(get_db)]
PersonID = Annotated[UUID, Depends(get_person_id)]
AdminPerson = Annotated[object, Depends(_require_admin_dep)]
