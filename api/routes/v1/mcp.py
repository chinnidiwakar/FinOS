"""
MCP token management + Phase 1 OAuth consent/grants (/v1/mcp).

Phase 0 (local stdio):
  GET  /v1/mcp/token         → { "token": str }  (session auth, mints lazily)
  POST /v1/mcp/token/rotate  → { "token": str }  (session auth, new key)

Phase 1 (remote OAuth connector, docs/ctx/mcp.md): these routes support the
human-consent step of the OAuth flow and the Settings → Connected Apps list.
The actual OAuth protocol endpoints (/authorize, /token, /register, /revoke,
the well-known metadata) are served by the separate mcp-oauth sidecar
(api/mcp/http_server.py + api/mcp/oauth_provider.py) — that process can't
live in this one because the `mcp` SDK's starlette pin conflicts with
FastAPI's (see docs/ctx/mcp.md). This file therefore duplicates a small
Redis key/schema contract (_PENDING_KEY, _CODE_KEY, the JSON field names)
rather than importing oauth_provider.py, which transitively imports the
`mcp` package this container doesn't (and shouldn't) have installed.

Consent flow: the sidecar's authorize() stores the SDK-validated params
under an opaque request_id (finos:mcp_oauth_pending:{request_id}) and
redirects here. GET .../pending/{request_id} lets the consent page render
client_name/scopes; POST .../approve mints the actual authorization code
(finos:mcp_oauth_code:{code}) tying it to *this* session's person_id, and
POST .../deny sends the client an access_denied error redirect. Both
consume (GETDEL) the pending entry — a stale/replayed request_id 404s.
"""

import json
import secrets
import time
import uuid
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

from fastapi import APIRouter, HTTPException

from api.core.deps import DB, PersonID
from api.core.redis import get_redis
from api.repos import mcp_oauth as oauth_repo
from api.repos import persons as persons_repo

router = APIRouter()

_PENDING_KEY = "finos:mcp_oauth_pending:{request_id}"
_CODE_KEY = "finos:mcp_oauth_code:{code}"
_AUTH_CODE_TTL_SECONDS = 120


def _construct_redirect_uri(redirect_uri: str, **params: str | None) -> str:
    """Same tiny helper as mcp.server.auth.provider.construct_redirect_uri —
    reimplemented locally rather than importing the `mcp` package into this
    (deliberately mcp-SDK-free) container."""
    parsed = urlparse(redirect_uri)
    query_params = [(k, v) for k, vs in parse_qs(parsed.query).items() for v in vs]
    for k, v in params.items():
        if v is not None:
            query_params.append((k, v))
    return urlunparse(parsed._replace(query=urlencode(query_params)))


@router.get("/token")
async def mcp_token(person_id: PersonID, db: DB) -> dict:
    """Return the current user's MCP token, minting one on first view."""
    return {"token": await persons_repo.ensure_mcp_token(db, person_id)}


@router.post("/token/rotate")
async def rotate_mcp_token(person_id: PersonID, db: DB) -> dict:
    """Issue a fresh MCP token (the previous key stops working)."""
    return {"token": await persons_repo.rotate_mcp_token(db, person_id)}


@router.get("/oauth/pending/{request_id}")
async def get_pending_authorization(request_id: str, person_id: PersonID) -> dict:
    """Consent page data — peek only, doesn't consume the pending request
    (the user may reload before deciding)."""
    redis = await get_redis()
    raw = await redis.get(_PENDING_KEY.format(request_id=request_id))
    if raw is None:
        raise HTTPException(404, "This connection request has expired. Ask claude.ai to reconnect.")
    data = json.loads(raw)
    return {"client_name": data.get("client_name") or "An MCP client", "scopes": data["scopes"]}


@router.post("/oauth/pending/{request_id}/approve")
async def approve_authorization(request_id: str, person_id: PersonID) -> dict:
    """Mint the authorization code tying this pending request to the
    logged-in person, and return the redirect_uri the consent page should
    navigate to next."""
    redis = await get_redis()
    raw = await redis.getdel(_PENDING_KEY.format(request_id=request_id))
    if raw is None:
        raise HTTPException(404, "This connection request has expired. Ask claude.ai to reconnect.")
    pending = json.loads(raw)

    code = secrets.token_urlsafe(32)
    code_bundle = {
        "client_id": pending["client_id"],
        "scopes": pending["scopes"],
        "expires_at": time.time() + _AUTH_CODE_TTL_SECONDS,
        "code_challenge": pending["code_challenge"],
        "redirect_uri": pending["redirect_uri"],
        "redirect_uri_provided_explicitly": pending["redirect_uri_provided_explicitly"],
        "resource": pending.get("resource"),
        "subject": str(person_id),
    }
    await redis.set(_CODE_KEY.format(code=code), json.dumps(code_bundle), ex=_AUTH_CODE_TTL_SECONDS)

    redirect_uri = _construct_redirect_uri(pending["redirect_uri"], code=code, state=pending.get("state"))
    return {"redirect_uri": redirect_uri}


@router.post("/oauth/pending/{request_id}/deny")
async def deny_authorization(request_id: str, person_id: PersonID) -> dict:
    redis = await get_redis()
    raw = await redis.getdel(_PENDING_KEY.format(request_id=request_id))
    if raw is None:
        raise HTTPException(404, "This connection request has expired.")
    pending = json.loads(raw)
    redirect_uri = _construct_redirect_uri(
        pending["redirect_uri"], error="access_denied", state=pending.get("state")
    )
    return {"redirect_uri": redirect_uri}


@router.get("/oauth/grants")
async def list_oauth_grants(person_id: PersonID, db: DB) -> list[dict]:
    """Settings → Connected Apps."""
    rows = await oauth_repo.list_grants_with_client_name_for_person(db, person_id)
    return [
        {
            "id": str(grant.id),
            "client_name": client_name or "Unknown client",
            "scopes": grant.scopes,
            "created_at": grant.created_at.isoformat(),
            "last_used_at": grant.last_used_at.isoformat() if grant.last_used_at else None,
            "revoked_at": grant.revoked_at.isoformat() if grant.revoked_at else None,
        }
        for grant, client_name in rows
    ]


@router.post("/oauth/grants/{grant_id}/revoke")
async def revoke_oauth_grant(grant_id: uuid.UUID, person_id: PersonID, db: DB) -> dict:
    grant = await oauth_repo.get_grant_by_id_for_person(db, grant_id, person_id)
    if grant is None:
        raise HTTPException(404, "Connection not found")
    await oauth_repo.revoke_grant(db, grant)
    return {"ok": True}
