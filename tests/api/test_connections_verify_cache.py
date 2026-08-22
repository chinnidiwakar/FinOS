"""
Regression guard: GET /v1/connections must cache token-verification results
instead of round-tripping to the OAuth provider on every call.

Found during the 2026-07-08 deep audit — verify_refresh_token() is a real
Google token-refresh exchange, not a read-only check, and list_connections
called it for every active connection on every page load (including the
dashboard's onboarding check, which fires on every new-user dashboard visit).
"""

import json
import uuid

import pytest

from api.core import crypto
from api.core.config import settings
from api.models.persons import Person
from api.repos import connections as repo
from api.routes.v1.connections import _state_key, callback, list_connections

_TEST_KEY = "FLyPp8OENQgRu5DXhTGqMQ75-6gwoFvl9cH5OT91muk="


@pytest.fixture(autouse=True)
def _encryption_key(monkeypatch):
    monkeypatch.setattr(settings, "encryption_key", _TEST_KEY)
    crypto._fernet.cache_clear()
    yield
    crypto._fernet.cache_clear()


@pytest.fixture(autouse=True)
def _configured_google(monkeypatch):
    monkeypatch.setattr(settings, "google_oauth_client_id", "cid")
    monkeypatch.setattr(settings, "google_oauth_client_secret", "secret")


@pytest.fixture(autouse=True)
async def _clear_redis_cache():
    import api.core.redis as redis_module

    # The module-level Redis client is a singleton bound to whichever event
    # loop first created it; pytest-asyncio gives each test function its own
    # loop, so a client cached from an earlier test breaks here ("Event loop
    # is closed"). Force a fresh client for this test's loop, then tear it
    # down again afterward so the next test does the same.
    redis_module._client = None
    redis = await redis_module.get_redis()
    yield
    async for key in redis.scan_iter("finos:conn_verify:*"):
        await redis.delete(key)
    await redis_module.close_redis()


@pytest.fixture
async def active_connection(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    await db_session.commit()
    conn = await repo.upsert(
        db_session, person_id=person.id, provider="google",
        external_account="test@gmail.com", refresh_token="refresh-token-value",
        access_token="access-token-value", token_expires_at=None, scopes="gmail.modify",
    )
    conn.status = "active"
    await db_session.commit()
    return person, conn


@pytest.mark.asyncio
async def test_second_call_within_ttl_skips_the_network_round_trip(db_session, active_connection, monkeypatch):
    person, conn = active_connection
    call_count = 0

    async def fake_verify(provider, connection, db):
        nonlocal call_count
        call_count += 1
        return True

    monkeypatch.setattr("api.routes.v1.connections.oauth.verify_refresh_token", fake_verify)

    await list_connections(person.id, db_session)
    await list_connections(person.id, db_session)

    assert call_count == 1  # second call served from the Redis cache


@pytest.mark.asyncio
async def test_network_error_result_is_not_cached(db_session, active_connection, monkeypatch):
    person, conn = active_connection
    call_count = 0

    async def fake_verify(provider, connection, db):
        nonlocal call_count
        call_count += 1
        return None  # network error — must never be cached

    monkeypatch.setattr("api.routes.v1.connections.oauth.verify_refresh_token", fake_verify)

    await list_connections(person.id, db_session)
    await list_connections(person.id, db_session)

    assert call_count == 2  # retried both times — an uncached miss each time


@pytest.mark.asyncio
async def test_invalid_result_still_marks_connection_broken_through_the_cache(db_session, active_connection, monkeypatch):
    person, conn = active_connection

    async def fake_verify(provider, connection, db):
        return False

    monkeypatch.setattr("api.routes.v1.connections.oauth.verify_refresh_token", fake_verify)

    await list_connections(person.id, db_session)

    await db_session.refresh(conn)
    assert conn.status == "error"


@pytest.mark.asyncio
async def test_reconnect_clears_stale_verify_cache(db_session, active_connection, monkeypatch):
    """
    Found live 2026-08-12: migrating to a new Google OAuth project, a broken
    connection's dead-token verdict got cached ("0", 15 min TTL). The user
    then reconnected successfully (fresh valid refresh_token stored via
    callback), but the very next /connections load re-read the *stale*
    pre-reconnect cache entry and immediately flipped the freshly-active
    connection back to 'error' — the reconnect appeared to silently fail.
    """
    import api.core.redis as redis_module

    person, conn = active_connection
    conn.status = "error"
    await db_session.commit()

    redis = await redis_module.get_redis()
    cache_key = f"finos:conn_verify:{conn.id}"
    await redis.setex(cache_key, 900, "0")  # stale "invalid" verdict from before the reconnect

    state = "test-state"
    await redis.setex(
        _state_key(state), 600,
        json.dumps({"person_id": str(person.id), "code_verifier": None}),
    )

    async def fake_exchange_code(provider, code, redirect_uri, code_verifier):
        return {
            "refresh_token": "new-live-token",
            "access_token": "new-access-token",
            "scope": "email https://www.googleapis.com/auth/gmail.modify openid",
            "expires_in": 3600,
        }

    async def fake_get_profile_email(self):
        return "test@gmail.com"

    monkeypatch.setattr("api.routes.v1.connections.oauth.exchange_code", fake_exchange_code)
    monkeypatch.setattr("api.services.gmail_client.GmailClient.get_profile_email", fake_get_profile_email)

    await callback("google", db_session, code="auth-code", state=state, error=None)

    assert await redis.get(cache_key) is None  # stale verdict must not survive the reconnect

    async def fake_verify(provider, connection, db):
        return True

    monkeypatch.setattr("api.routes.v1.connections.oauth.verify_refresh_token", fake_verify)
    await list_connections(person.id, db_session)

    await db_session.refresh(conn)
    assert conn.status == "active"  # not clobbered back to 'error' by the stale cache
