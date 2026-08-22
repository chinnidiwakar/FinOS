"""
Protocol-level tests for api/mcp/oauth_provider.py — the FinOSOAuthProvider
backing the Phase 1 remote MCP connector. Requires the `mcp` SDK, so this
suite runs under the isolated api/mcp/.venv, not the main test suite:

    api/mcp/.venv/bin/pip install -r api/mcp/requirements-dev.txt
    api/mcp/.venv/bin/pytest api/mcp/tests/

Covers the correctness properties flagged during design review: the
Redis-stored AuthorizationCode bundle round-trips faithfully (including the
code_challenge the SDK's own TokenHandler PKCE-verifies — that check itself
is vendored SDK code, not exercised here), single-use codes via GETDEL,
refresh rotation mutates the existing grant row rather than duplicating it,
revocation takes effect immediately, and the token-bridge in api/mcp/tools.py
(OAuth access token → grant → that person's mcp_token) resolves correctly
and respects revocation.
"""

import time
import uuid
from datetime import timedelta

import pytest
from mcp.server.auth.middleware.auth_context import auth_context_var
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationParams,
    RegistrationError,
)
from mcp.shared.auth import OAuthClientInformationFull

from api.mcp import tools
from api.mcp.oauth_provider import DEFAULT_SCOPE, FinOSOAuthProvider
from api.models.persons import Person
from api.repos import mcp_oauth as oauth_repo
from api.repos import persons as persons_repo

pytestmark = pytest.mark.asyncio


def _client_info(**overrides) -> OAuthClientInformationFull:
    return OAuthClientInformationFull(
        client_id=overrides.pop("client_id", "client-1"),
        redirect_uris=["https://claude.ai/api/mcp/callback"],
        token_endpoint_auth_method="none",
        client_name="claude.ai",
        **overrides,
    )


@pytest.fixture
async def person(db_session):
    p = Person(id=uuid.uuid4(), name="Test")
    db_session.add(p)
    await db_session.commit()
    return p


@pytest.fixture
def provider():
    return FinOSOAuthProvider()


async def test_register_and_get_client_round_trip(provider):
    client_info = _client_info()
    await provider.register_client(client_info)

    fetched = await provider.get_client("client-1")
    assert fetched is not None
    assert fetched.client_name == "claude.ai"
    assert fetched.redirect_uris == client_info.redirect_uris
    assert await provider.get_client("nope") is None


async def test_registered_client_scope_persists_and_validates(provider):
    """Regression guard for a live bug: mcp_oauth_clients never persisted
    `scope`, so get_client() always rehydrated scope=None and the SDK's own
    OAuthClientMetadata.validate_scope() rejected every /authorize request
    with invalid_scope, even seconds after a successful registration."""
    client_info = _client_info(scope=DEFAULT_SCOPE)
    await provider.register_client(client_info)

    fetched = await provider.get_client("client-1")
    assert fetched is not None
    assert fetched.scope == DEFAULT_SCOPE
    assert fetched.validate_scope(DEFAULT_SCOPE) == [DEFAULT_SCOPE]


async def test_register_client_rate_limited(provider):
    for i in range(10):
        await provider.register_client(_client_info(client_id=f"client-{i}"))
    with pytest.raises(RegistrationError):
        await provider.register_client(_client_info(client_id="client-11"))


async def test_authorize_stores_pending_bundle_and_returns_consent_redirect(provider):
    client_info = _client_info()
    params = AuthorizationParams(
        state="xyz",
        scopes=[DEFAULT_SCOPE],
        code_challenge="challenge-value",
        redirect_uri="https://claude.ai/api/mcp/callback",
        redirect_uri_provided_explicitly=True,
    )

    redirect = await provider.authorize(client_info, params)

    assert "/mcp-connect?request_id=" in redirect
    request_id = redirect.split("request_id=")[1]

    import json

    from api.core.redis import get_redis

    redis = await get_redis()
    raw = await redis.get(f"finos:mcp_oauth_pending:{request_id}")
    assert raw is not None
    bundle = json.loads(raw)
    assert bundle["client_id"] == "client-1"
    assert bundle["code_challenge"] == "challenge-value"
    assert bundle["redirect_uri"] == "https://claude.ai/api/mcp/callback"


async def _seed_code(person_id: uuid.UUID, **overrides) -> str:
    import json
    import secrets

    from api.core.redis import get_redis

    code = secrets.token_urlsafe(24)
    bundle = {
        "client_id": "client-1",
        "scopes": [DEFAULT_SCOPE],
        "expires_at": time.time() + 120,
        "code_challenge": "challenge-value",
        "redirect_uri": "https://claude.ai/api/mcp/callback",
        "redirect_uri_provided_explicitly": True,
        "resource": None,
        "subject": str(person_id),
        **overrides,
    }
    redis = await get_redis()
    await redis.set(f"finos:mcp_oauth_code:{code}", json.dumps(bundle), ex=120)
    return code


async def test_load_and_exchange_authorization_code_mints_grant(provider, db_session, person):
    client_info = _client_info()
    await provider.register_client(client_info)
    code = await _seed_code(person.id)

    auth_code = await provider.load_authorization_code(client_info, code)
    assert auth_code is not None
    assert auth_code.code_challenge == "challenge-value"  # what the SDK's TokenHandler PKCE-verifies
    assert auth_code.subject == str(person.id)

    token = await provider.exchange_authorization_code(client_info, auth_code)
    assert token.access_token and token.refresh_token

    grant = await oauth_repo.get_grant_by_access_token(db_session, token.access_token)
    assert grant is not None
    assert grant.person_id == person.id

    # ensure_mcp_token side effect — the underlying Phase 0 credential now exists
    mcp_token = await persons_repo.ensure_mcp_token(db_session, person.id)
    assert mcp_token  # already minted, not freshly created by this call


async def test_authorization_code_is_single_use(provider, person):
    client_info = _client_info()
    code = await _seed_code(person.id)

    first = await provider.load_authorization_code(client_info, code)
    assert first is not None

    second = await provider.load_authorization_code(client_info, code)
    assert second is None  # GETDEL already consumed it


async def test_refresh_rotation_invalidates_old_refresh_token_and_reuses_row(provider, db_session, person):
    client_info = _client_info()
    await provider.register_client(client_info)
    code = await _seed_code(person.id)
    auth_code = await provider.load_authorization_code(client_info, code)
    first_tokens = await provider.exchange_authorization_code(client_info, auth_code)

    old_refresh = first_tokens.refresh_token
    refresh_obj = await provider.load_refresh_token(client_info, old_refresh)
    assert refresh_obj is not None

    second_tokens = await provider.exchange_refresh_token(client_info, refresh_obj, [DEFAULT_SCOPE])
    assert second_tokens.access_token != first_tokens.access_token
    assert second_tokens.refresh_token != old_refresh

    assert await provider.load_refresh_token(client_info, old_refresh) is None  # rotated away
    assert await provider.load_access_token(first_tokens.access_token) is None  # old access token dead too

    grants = await oauth_repo.list_grants_for_person(db_session, person.id)
    assert len(grants) == 1  # rotation mutated the existing row, no duplicate


async def test_revoke_immediately_blocks_load_access_token(provider, person):
    client_info = _client_info()
    await provider.register_client(client_info)
    code = await _seed_code(person.id)
    auth_code = await provider.load_authorization_code(client_info, code)
    tokens = await provider.exchange_authorization_code(client_info, auth_code)

    loaded = await provider.load_access_token(tokens.access_token)
    assert loaded is not None

    await provider.revoke_token(AccessToken(token=tokens.access_token, client_id="client-1", scopes=[DEFAULT_SCOPE]))

    assert await provider.load_access_token(tokens.access_token) is None


async def test_load_access_token_rejects_expired_grant(provider, db_session, person):
    await oauth_repo.create_client(
        db_session, client_id="client-1", client_name="claude.ai",
        redirect_uris=["https://claude.ai/cb"], token_endpoint_auth_method="none",
    )
    grant = await oauth_repo.create_grant(
        db_session, client_id="client-1", person_id=person.id, scopes=DEFAULT_SCOPE,
        access_token_ttl=timedelta(seconds=-1), refresh_token_ttl=timedelta(days=30),
    )
    assert await provider.load_access_token(grant.access_token) is None


# ── Token bridge (api/mcp/tools.py) ──────────────────────────────────────────


async def test_tools_resolve_mcp_token_from_oauth_access_token(db_session, person):
    await oauth_repo.create_client(
        db_session, client_id="client-1", client_name="claude.ai",
        redirect_uris=["https://claude.ai/cb"], token_endpoint_auth_method="none",
    )
    grant = await oauth_repo.create_grant(
        db_session, client_id="client-1", person_id=person.id, scopes=DEFAULT_SCOPE,
        access_token_ttl=timedelta(hours=1), refresh_token_ttl=timedelta(days=30),
    )
    expected_mcp_token = await persons_repo.ensure_mcp_token(db_session, person.id)

    access_token = AccessToken(token=grant.access_token, client_id="client-1", scopes=[DEFAULT_SCOPE])
    ctx_token = auth_context_var.set(AuthenticatedUser(access_token))
    try:
        resolved = await tools._token_for_request()
    finally:
        auth_context_var.reset(ctx_token)

    assert resolved == expected_mcp_token


async def test_tools_reject_revoked_grant(db_session, person):
    await oauth_repo.create_client(
        db_session, client_id="client-1", client_name="claude.ai",
        redirect_uris=["https://claude.ai/cb"], token_endpoint_auth_method="none",
    )
    grant = await oauth_repo.create_grant(
        db_session, client_id="client-1", person_id=person.id, scopes=DEFAULT_SCOPE,
        access_token_ttl=timedelta(hours=1), refresh_token_ttl=timedelta(days=30),
    )
    await oauth_repo.revoke_grant(db_session, grant)

    access_token = AccessToken(token=grant.access_token, client_id="client-1", scopes=[DEFAULT_SCOPE])
    ctx_token = auth_context_var.set(AuthenticatedUser(access_token))
    try:
        with pytest.raises(PermissionError):
            await tools._token_for_request()
    finally:
        auth_context_var.reset(ctx_token)
