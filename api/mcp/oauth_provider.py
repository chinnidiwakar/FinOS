"""
FinOSOAuthProvider — the ~8-method OAuthAuthorizationServerProvider Protocol
implementation backing the Phase 1 remote MCP connector (api/mcp/http_server.py).

Two storage tiers, deliberately different:
  - Ephemeral, single-use state (the pending-consent bundle written by
    `authorize()`, and the authorization code written once the human
    approves) lives in Redis with a short TTL — mirrors the existing
    finos:oauth_state:* pattern in api/routes/v1/connections.py's Google
    OAuth-client flow, for the same reason: it doesn't need to survive past
    one redirect round trip, and RFC 6749 §10.5 wants codes to expire fast.
  - Persistent, revocable grants (one row per "Connected App") live in
    Postgres via api/repos/mcp_oauth.py, since Settings → Connected Apps
    needs to list/revoke them after the fact.

Consent flow: `authorize()` stores the SDK-validated AuthorizationParams
bundle under an opaque `request_id` and redirects to
`{public_base_url}/mcp-connect?request_id=...`. That page (and the
session-authed approval route in api/routes/v1/mcp.py) only ever handle
that opaque id — never re-parse client_id/redirect_uri/code_challenge from
the browser, which would reopen the redirect-confusion risk the SDK's own
upfront validation already closed.

Token bridge: exchange_authorization_code/exchange_refresh_token mint an
OAuth grant (mcp_oauth_grants) whose `subject` is the FinOS person_id. The
grant itself is never used to call FinOS's `/v1/*` routes directly — see
api/mcp/tools.py for why (it resolves that person's Phase-0 mcp_token
instead, keeping the two credential spaces independently revocable).
"""

from __future__ import annotations

import json
import secrets
import time
import uuid
from datetime import UTC, datetime, timedelta

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    RegistrationError,
    TokenError,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from api.core.config import settings
from api.core.database import AsyncSessionLocal
from api.core.redis import get_redis
from api.repos import mcp_oauth as oauth_repo
from api.repos import persons as persons_repo

ACCESS_TOKEN_TTL = timedelta(hours=1)
REFRESH_TOKEN_TTL = timedelta(days=30)
AUTH_CODE_TTL_SECONDS = 120
PENDING_REQUEST_TTL_SECONDS = 300
DEFAULT_SCOPE = "finos:read"

_PENDING_KEY = "finos:mcp_oauth_pending:{request_id}"
_CODE_KEY = "finos:mcp_oauth_code:{code}"
_RATE_LIMIT_KEY = "finos:mcp_oauth_rl:{route}"
_RATE_LIMIT_MAX_PER_MINUTE = 10


async def _check_rate_limit(route: str) -> None:
    """Coarse, global (not per-IP — the Protocol methods don't receive the
    request) throttle on /register and /token. Enough to stop registration
    spam bloating mcp_oauth_clients for a single-person app; not a general
    abuse-prevention layer."""
    redis = await get_redis()
    key = _RATE_LIMIT_KEY.format(route=route)
    count = await redis.incr(key)
    if count == 1:
        await redis.expire(key, 60)
    if count > _RATE_LIMIT_MAX_PER_MINUTE:
        raise RegistrationError(error="invalid_client_metadata", error_description="Rate limit exceeded, try again shortly.")


def _client_to_row_kwargs(client_info: OAuthClientInformationFull) -> dict:
    return {
        "client_id": client_info.client_id,
        "client_name": client_info.client_name,
        "redirect_uris": [str(u) for u in (client_info.redirect_uris or [])],
        "token_endpoint_auth_method": client_info.token_endpoint_auth_method or "none",
        "client_secret": client_info.client_secret,
        "client_secret_expires_at": (
            None
            if not client_info.client_secret_expires_at
            else datetime.fromtimestamp(client_info.client_secret_expires_at, tz=UTC)
        ),
        "scope": client_info.scope,
    }


def _row_to_client(row) -> OAuthClientInformationFull:
    return OAuthClientInformationFull(
        client_id=row.client_id,
        client_name=row.client_name,
        redirect_uris=row.redirect_uris,
        token_endpoint_auth_method=row.token_endpoint_auth_method,
        client_secret=row.client_secret,
        client_secret_expires_at=(int(row.client_secret_expires_at.timestamp()) if row.client_secret_expires_at else None),
        scope=row.scope,
    )


class FinOSOAuthProvider(OAuthAuthorizationServerProvider):
    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        async with AsyncSessionLocal() as session:
            row = await oauth_repo.get_client_by_client_id(session, client_id)
        return _row_to_client(row) if row else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        if not client_info.client_id:
            raise RegistrationError(error="invalid_client_metadata", error_description="client_id is required")
        await _check_rate_limit("register")
        async with AsyncSessionLocal() as session:
            await oauth_repo.create_client(session, **_client_to_row_kwargs(client_info))

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        request_id = secrets.token_urlsafe(24)
        bundle = {
            "client_id": client.client_id,
            "client_name": client.client_name,
            "state": params.state,
            "scopes": params.scopes or (client.scope.split(" ") if client.scope else [DEFAULT_SCOPE]),
            "code_challenge": params.code_challenge,
            "redirect_uri": str(params.redirect_uri),
            "redirect_uri_provided_explicitly": params.redirect_uri_provided_explicitly,
            "resource": params.resource,
        }
        redis = await get_redis()
        await redis.set(_PENDING_KEY.format(request_id=request_id), json.dumps(bundle), ex=PENDING_REQUEST_TTL_SECONDS)
        return f"{settings.public_base_url}/mcp-connect?request_id={request_id}"

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        redis = await get_redis()
        key = _CODE_KEY.format(code=authorization_code)
        # Atomic read+delete: single-use enforcement even under a race
        # between two concurrent redemption attempts of the same code.
        raw = await redis.getdel(key)
        if raw is None:
            return None
        data = json.loads(raw)
        return AuthorizationCode(
            code=authorization_code,
            scopes=data["scopes"],
            expires_at=data["expires_at"],
            client_id=data["client_id"],
            code_challenge=data["code_challenge"],
            redirect_uri=data["redirect_uri"],
            redirect_uri_provided_explicitly=data["redirect_uri_provided_explicitly"],
            resource=data.get("resource"),
            subject=data.get("subject"),
        )

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        if not authorization_code.subject:
            raise TokenError(error="invalid_grant", error_description="authorization code has no associated person")
        person_id = uuid.UUID(authorization_code.subject)
        async with AsyncSessionLocal() as session:
            await persons_repo.ensure_mcp_token(session, person_id)
            grant = await oauth_repo.create_grant(
                session,
                client_id=client.client_id,
                person_id=person_id,
                scopes=" ".join(authorization_code.scopes),
                access_token_ttl=ACCESS_TOKEN_TTL,
                refresh_token_ttl=REFRESH_TOKEN_TTL,
            )
        return OAuthToken(
            access_token=grant.access_token,
            token_type="Bearer",
            expires_in=int(ACCESS_TOKEN_TTL.total_seconds()),
            refresh_token=grant.refresh_token,
            scope=grant.scopes,
        )

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str) -> RefreshToken | None:
        async with AsyncSessionLocal() as session:
            grant = await oauth_repo.get_grant_by_refresh_token(session, refresh_token)
        if grant is None or grant.revoked_at is not None or grant.client_id != client.client_id:
            return None
        if grant.refresh_token_expires_at.timestamp() < time.time():
            return None
        return RefreshToken(
            token=grant.refresh_token,
            client_id=grant.client_id,
            scopes=grant.scopes.split(" "),
            expires_at=int(grant.refresh_token_expires_at.timestamp()),
            subject=str(grant.person_id),
        )

    async def exchange_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: RefreshToken,
        scopes: list[str],
    ) -> OAuthToken:
        async with AsyncSessionLocal() as session:
            grant = await oauth_repo.get_grant_by_refresh_token(session, refresh_token.token)
            if grant is None or grant.revoked_at is not None:
                raise TokenError(error="invalid_grant", error_description="refresh token is no longer valid")
            grant = await oauth_repo.rotate_grant_tokens(
                session, grant, access_token_ttl=ACCESS_TOKEN_TTL, refresh_token_ttl=REFRESH_TOKEN_TTL
            )
        return OAuthToken(
            access_token=grant.access_token,
            token_type="Bearer",
            expires_in=int(ACCESS_TOKEN_TTL.total_seconds()),
            refresh_token=grant.refresh_token,
            scope=grant.scopes,
        )

    async def load_access_token(self, token: str) -> AccessToken | None:
        async with AsyncSessionLocal() as session:
            grant = await oauth_repo.get_grant_by_access_token(session, token)
        if grant is None or grant.revoked_at is not None:
            return None
        if grant.access_token_expires_at.timestamp() < time.time():
            return None
        return AccessToken(
            token=grant.access_token,
            client_id=grant.client_id,
            scopes=grant.scopes.split(" "),
            expires_at=int(grant.access_token_expires_at.timestamp()),
            resource=f"{settings.public_base_url}/mcp",
            subject=str(grant.person_id),
        )

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        async with AsyncSessionLocal() as session:
            grant = await oauth_repo.get_grant_by_access_token(session, token.token)
            if grant is None:
                grant = await oauth_repo.get_grant_by_refresh_token(session, token.token)
            if grant is not None and grant.revoked_at is None:
                await oauth_repo.revoke_grant(session, grant)
