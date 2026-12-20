"""
Generic OAuth 2.0 Authorization-Code helpers for the connections framework.

Provider-agnostic: each function takes a Provider (api/services/connections/
providers.py) and talks to its auth/token/revoke endpoints directly over httpx —
no provider SDK needed at runtime.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
from urllib.parse import urlencode

import httpx

from api.services.connections.providers import Provider

logger = logging.getLogger(__name__)

_PERMANENT_AUTH_MARKERS = (
    "invalid_grant",
    "invalid_client",
    "unauthorized_client",
    "expired or revoked",
    "token has been revoked",
)

_TRANSIENT_CLASS_NAMES = (
    "ServerNotFoundError",
    "TransportError",
    "ConnectError",
    "ReadTimeout",
    "ConnectTimeout",
    "TemporaryFailure",
)

_TRANSIENT_MSG_MARKERS = (
    "unable to find the server",
    "name or service not known",
    "temporary failure in name resolution",
    "nodename nor servname",
    "network is unreachable",
    "connection reset",
    "connection refused",
    "timed out",
    "timeout",
    "dns",
)


def is_transient_network_error(exc: BaseException) -> bool:
    """
    Return True when an exception looks like a temporary DNS/network/timeout
    failure rather than a permanent OAuth token revocation (invalid_grant).

    Callers should keep the connection `active` on transient failures so the
    next scheduled sync retries automatically instead of forcing reconnect.
    """
    cur: BaseException | None = exc
    seen: set[int] = set()
    while cur is not None and id(cur) not in seen and len(seen) < 6:
        seen.add(id(cur))
        msg = str(cur).lower()
        if any(m in msg for m in _PERMANENT_AUTH_MARKERS):
            return False
        if isinstance(cur, (OSError, TimeoutError, ConnectionError, httpx.TransportError)):
            return True
        if type(cur).__name__ in _TRANSIENT_CLASS_NAMES:
            return True
        if any(m in msg for m in _TRANSIENT_MSG_MARKERS):
            return True
        cur = cur.__cause__ or cur.__context__
    return False


def _generate_pkce_pair() -> tuple[str, str]:
    """RFC 7636 S256: (code_verifier, code_challenge)."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def build_authorize_url(provider: Provider, redirect_uri: str, state: str) -> tuple[str, str | None]:
    """Returns (auth_url, code_verifier). code_verifier is None unless provider.use_pkce."""
    params = {
        "client_id": provider.client_id(),
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(provider.scopes),
        "state": state,
        **provider.extra_auth_params,
    }
    code_verifier = None
    if provider.use_pkce:
        code_verifier, code_challenge = _generate_pkce_pair()
        params["code_challenge"] = code_challenge
        params["code_challenge_method"] = "S256"
    return f"{provider.auth_uri}?{urlencode(params)}", code_verifier


async def exchange_code(
    provider: Provider, code: str, redirect_uri: str, code_verifier: str | None = None
) -> dict:
    """
    Exchange an authorization code for tokens. Returns the raw token response
    (access_token, refresh_token, expires_in, scope, …). Raises on HTTP error.
    """
    data = {
        "client_id": provider.client_id(),
        "client_secret": provider.client_secret(),
        "code": code,
        "grant_type": "authorization_code",
        "redirect_uri": redirect_uri,
    }
    if code_verifier:
        data["code_verifier"] = code_verifier
    async with httpx.AsyncClient(timeout=15) as http:
        resp = await http.post(provider.token_uri, data=data)
    resp.raise_for_status()
    return resp.json()


async def refresh_access_token(provider: Provider, refresh_token: str) -> dict:
    """
    Exchange a refresh token for a fresh access token. Returns the raw token
    response — callers must persist `refresh_token` from the result if present,
    since providers may rotate it on every use (IndMoney's grant_types_supported
    includes refresh_token; rotation-on-use is standard OAuth security practice,
    not confirmed IndMoney-specific, so treat any absence defensively — see
    api/services/indmoney_networth_sync.py). Raises on HTTP error.
    """
    async with httpx.AsyncClient(timeout=15) as http:
        resp = await http.post(
            provider.token_uri,
            data={
                "client_id": provider.client_id(),
                "client_secret": provider.client_secret(),
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
    resp.raise_for_status()
    return resp.json()


async def verify_refresh_token(provider: Provider, connection, db) -> bool | None:
    """
    Probe whether a refresh token is still valid by actually redeeming it.

    Persists any rotated refresh_token back onto the connection on success.
    This is required for providers that invalidate the old refresh_token on
    every redemption (confirmed live for IndMoney 2026-08-06) — without this,
    the mere act of checking validity (e.g. on every /connections page load)
    silently orphans the connection: the check redeems the token, a new one
    comes back, and if it's discarded the next *real* use fails with
    invalid_grant because FinOS is still holding the now-dead old one. Safe
    for non-rotating providers too (Google) — the "rotated" token there is
    just the same value re-persisted, a no-op upsert.

    Returns:
      True  — token is valid (got a new access_token)
      False — token is explicitly invalid (invalid_grant / revoked)
      None  — could not determine (network error, unexpected HTTP status)

    Callers should only mark a connection broken on False, not on None.
    """
    from api.repos import connections as connections_repo

    refresh_token = connections_repo.refresh_token_of(connection)
    try:
        async with httpx.AsyncClient(timeout=10) as http:
            resp = await http.post(
                provider.token_uri,
                data={
                    "client_id": provider.client_id(),
                    "client_secret": provider.client_secret(),
                    "refresh_token": refresh_token,
                    "grant_type": "refresh_token",
                },
            )
        if resp.status_code == 200:
            new_refresh_token = resp.json().get("refresh_token")
            if new_refresh_token and new_refresh_token != refresh_token:
                await connections_repo.upsert(
                    db,
                    person_id=connection.person_id,
                    provider=connection.provider,
                    external_account=connection.external_account,
                    refresh_token=new_refresh_token,
                )
            return True
        if resp.status_code in (400, 401):
            logger.warning("oauth: verify_refresh_token got %s for %s", resp.status_code, provider.key)
            return False
        return None
    except Exception as e:
        logger.warning("oauth: verify_refresh_token network error for %s: %s", provider.key, e)
        return None


async def revoke_token(provider: Provider, token: str) -> None:
    """Best-effort token revocation — logs and swallows failures."""
    try:
        async with httpx.AsyncClient(timeout=15) as http:
            await http.post(
                provider.revoke_uri,
                data={"token": token},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
    except Exception as e:  # noqa: BLE001 — revocation is best-effort
        logger.warning("oauth: revoke failed for %s: %s", provider.key, e)
