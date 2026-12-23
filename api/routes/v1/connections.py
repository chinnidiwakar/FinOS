"""
Per-profile external service connections (OAuth connectors).

Flow (Authorization Code):
  1. GET  /authorize        → returns a Google consent URL; `state` → person_id
                              stored in Redis (the session cookie is NOT reliably
                              sent on the cross-site callback, so identity rides
                              in `state`).
  2. GET  /{provider}/callback → exchange code, capture the connected mailbox,
                              store encrypted tokens, redirect back to the web app.
  3. PATCH/DELETE/POST sync → manage an existing connection.
"""

from __future__ import annotations

import json
import logging
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse
from sqlalchemy import text

from api.core.config import settings
from api.core.deps import DB, PersonID
from api.repos import connections as repo
from api.schemas.connections import (
    AutoSyncUpdate,
    ConnectionRead,
    ConnectionsResponse,
    EmailMessageRead,
    ProviderCard,
)
from api.services.connections import oauth
from api.services.connections.providers import get_provider, list_providers
from api.services.email_ingest import sync_connection

logger = logging.getLogger(__name__)
router = APIRouter()

_STATE_TTL = 600  # seconds
_VERIFY_CACHE_TTL = 900  # 15 min — token verification result cache


def _state_key(state: str) -> str:
    return f"finos:oauth_state:{state}"


def _verify_cache_key(connection_id) -> str:
    return f"finos:conn_verify:{connection_id}"


def _redirect_uri(provider_key: str) -> str:
    # Browser-facing path; Next.js rewrites /api/v1 → the FastAPI /v1 router.
    return f"{settings.public_base_url}/api/v1/connections/{provider_key}/callback"


@router.get("", response_model=ConnectionsResponse)
async def list_connections(person_id: PersonID, db: DB):
    """Provider catalog + this person's existing connections, with live token verification."""
    conns = await repo.list_for_person(db, person_id)

    # Live-verify every active connection so the UI never shows stale "Connected".
    # Only mark broken on an explicit invalid_grant (False); network errors (None) are ignored.
    # Cached in Redis for _VERIFY_CACHE_TTL: this is a real Google token-refresh
    # round trip, not a read-only check, and was firing on every page load that
    # touches connections (e.g. the dashboard's onboarding check) — cache only
    # definitive results (True/False), never a transient network miss, so a
    # blip can't get "stuck" for the TTL window.
    from api.core.redis import get_redis
    redis = await get_redis()

    for conn in conns:
        if conn.status != "active":
            continue
        provider = get_provider(conn.provider)
        if not (provider and provider.is_configured()):
            continue

        cache_key = _verify_cache_key(conn.id)
        cached = await redis.get(cache_key)
        if cached is not None:
            valid = cached.decode() == "1" if isinstance(cached, bytes) else cached == "1"
        else:
            valid = await oauth.verify_refresh_token(provider, conn, db)
            if valid is not None:
                await redis.setex(cache_key, _VERIFY_CACHE_TTL, "1" if valid else "0")

        if valid is False:
            await repo.set_status(db, conn, status="error", last_error="Token revoked or expired — reconnect.")

    by_provider: dict[str, list[ConnectionRead]] = {}
    for c in conns:
        by_provider.setdefault(c.provider, []).append(ConnectionRead.model_validate(c))

    cards = [
        ProviderCard(
            key=p.key,
            display_name=p.display_name,
            description=p.description,
            configured=p.is_configured(),
            connections=by_provider.get(p.key, []),
        )
        for p in list_providers()
    ]
    return ConnectionsResponse(providers=cards)


@router.get("/messages", response_model=list[EmailMessageRead])
async def email_messages(person_id: PersonID, db: DB, limit: int = 50):
    """
    Recent emails the ingest poller has touched for this profile — newest first.
    Surfaces parser misses: status 'skipped' / 'unresolved_account' / 'error'.
    """
    limit = max(1, min(limit, 200))
    res = await db.execute(
        text("""
            SELECT gmail_msg_id, status, sender, subject, error, txn_id,
                   received_at, processed_at
            FROM email_messages
            WHERE person_id = :pid
            ORDER BY processed_at DESC
            LIMIT :lim
        """),
        {"pid": str(person_id), "lim": limit},
    )
    return [EmailMessageRead(**dict(r)) for r in res.mappings().all()]


@router.get("/{provider_key}/authorize")
async def authorize(provider_key: str, person_id: PersonID):
    """Return the OAuth consent URL for a provider."""
    provider = get_provider(provider_key)
    if provider is None:
        raise HTTPException(status_code=404, detail="Unknown provider")
    if not provider.is_configured():
        raise HTTPException(status_code=400, detail="Provider not configured on the server")

    state = secrets.token_urlsafe(32)
    auth_url, code_verifier = oauth.build_authorize_url(provider, _redirect_uri(provider_key), state)

    from api.core.redis import get_redis

    redis = await get_redis()
    await redis.setex(
        _state_key(state), _STATE_TTL,
        json.dumps({"person_id": str(person_id), "code_verifier": code_verifier}),
    )

    return {"auth_url": auth_url}


@router.get("/{provider_key}/callback")
async def callback(
    provider_key: str,
    db: DB,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    """OAuth redirect target. Identity comes from `state`, not the cookie."""
    web = f"{settings.public_base_url}/connections"
    provider = get_provider(provider_key)
    if provider is None:
        return RedirectResponse(f"{web}?error=unknown_provider", status_code=302)
    if error or not code or not state:
        from urllib.parse import quote
        return RedirectResponse(f"{web}?error={quote(error or 'missing_code', safe='')}", status_code=302)

    from api.core.redis import get_redis

    redis = await get_redis()
    raw = await redis.getdel(_state_key(state))
    if not raw:
        return RedirectResponse(f"{web}?error=expired_state", status_code=302)
    blob = json.loads(raw.decode() if isinstance(raw, bytes) else raw)
    person_id = UUID(blob["person_id"])
    code_verifier = blob.get("code_verifier")

    try:
        token = await oauth.exchange_code(provider, code, _redirect_uri(provider_key), code_verifier)
    except Exception:
        logger.exception("connections: token exchange failed for %s", provider_key)
        return RedirectResponse(f"{web}?error=token_exchange_failed", status_code=302)

    refresh_token = token.get("refresh_token")
    if not refresh_token:
        # No refresh token → re-consent needed (user previously granted without revoke).
        return RedirectResponse(f"{web}?error=no_refresh_token", status_code=302)

    expires_at = None
    if token.get("expires_in"):
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=int(token["expires_in"]))

    # The capability scope must actually be granted — a user can untick sensitive
    # scopes on the consent screen, leaving a token that can't do the job.
    granted = set((token.get("scope") or "").split())
    if provider.capability == "gmail_ingest" and "https://www.googleapis.com/auth/gmail.modify" not in granted:
        logger.warning("connections: gmail.modify not granted (got %s)", granted)
        return RedirectResponse(f"{web}?error=gmail_permission_required", status_code=302)
    if provider.capability == "indmoney_networth_sync" and granted and "portfolio:read" not in granted:
        # Permissive when `scope` is absent from the token response entirely —
        # RFC 6749 only requires it echoed back "if different from requested",
        # not guaranteed present.
        logger.warning("connections: portfolio:read not granted (got %s)", granted)
        return RedirectResponse(f"{web}?error=indmoney_permission_required", status_code=302)

    # Identify the connected account. Non-fatal for Gmail: a profile lookup
    # hiccup shouldn't lose the connection or 500 the callback.
    external_account = None
    if provider.capability == "gmail_ingest":
        from api.services.gmail_client import GmailClient

        gmail = GmailClient(
            client_id=provider.client_id(),
            client_secret=provider.client_secret(),
            refresh_token=refresh_token,
        )
        try:
            external_account = await gmail.get_profile_email()
        except Exception:
            logger.exception("connections: get_profile_email failed for %s", provider_key)
    elif provider.capability == "indmoney_networth_sync":
        # No per-account profile lookup available (unlike Gmail's email address) —
        # a fixed constant, not None, so re-connecting updates the same row
        # instead of creating a duplicate (Postgres treats NULL != NULL in the
        # (person_id, provider, external_account) unique constraint).
        external_account = "indmoney"

    conn = await repo.upsert(
        db,
        person_id=person_id,
        provider=provider_key,
        external_account=external_account,
        refresh_token=refresh_token,
        access_token=token.get("access_token"),
        token_expires_at=expires_at,
        scopes=token.get("scope"),
    )
    # A reconnect always invalidates any previously cached verify verdict —
    # without this, a stale "invalid" result from before the reconnect (e.g.
    # the just-retired OAuth client's dead token) survives the 15-min TTL and
    # immediately flips the freshly-active connection back to 'error' on the
    # very next /connections load.
    await redis.delete(_verify_cache_key(conn.id))
    return RedirectResponse(f"{web}?connected={provider_key}", status_code=302)


@router.patch("/{connection_id}", response_model=ConnectionRead)
async def update_connection(connection_id: UUID, body: AutoSyncUpdate, person_id: PersonID, db: DB):
    conn = await repo.set_auto_sync(db, person_id, connection_id, body.auto_sync)
    if conn is None:
        raise HTTPException(status_code=404, detail="Connection not found")
    return ConnectionRead.model_validate(conn)


@router.delete("/{connection_id}")
async def disconnect(connection_id: UUID, person_id: PersonID, db: DB):
    conn = await repo.get(db, person_id, connection_id)
    if conn is None:
        raise HTTPException(status_code=404, detail="Connection not found")

    provider = get_provider(conn.provider)
    token = repo.refresh_token_of(conn)
    await repo.delete(db, person_id, connection_id)
    if provider is not None:
        await oauth.revoke_token(provider, token)
    return {"ok": True}


@router.post("/{connection_id}/sync")
async def sync_now(connection_id: UUID, person_id: PersonID, db: DB):
    conn = await repo.get(db, person_id, connection_id)
    if conn is None:
        raise HTTPException(status_code=404, detail="Connection not found")
    try:
        if conn.provider == "indmoney":
            from api.services.indmoney_networth_sync import sync_indmoney_connection

            counts = await sync_indmoney_connection(db, conn)
        else:
            counts = await sync_connection(db, conn, discovery=True)
        await repo.set_status(
            db, conn, status="active", last_error=None,
            last_synced_at=datetime.now(timezone.utc),
        )
        return {"ok": True, "counts": counts}
    except Exception as e:  # noqa: BLE001
        logger.exception("connections: manual sync failed for %s", connection_id)
        try:
            await db.rollback()
        except Exception:  # noqa: BLE001
            pass
        if oauth.is_transient_network_error(e):
            await repo.set_status(db, conn, status="active", last_error=str(e)[:500])
        else:
            await repo.set_status(db, conn, status="error", last_error=str(e)[:500])
        raise HTTPException(status_code=502, detail="Sync failed") from e
