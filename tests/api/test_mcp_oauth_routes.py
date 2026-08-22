"""
HTTP-layer tests for the Phase 1 consent/grants routes in api/routes/v1/mcp.py
(GET/POST /v1/mcp/oauth/*). These routes deliberately duplicate a small
Redis key/schema contract from api/mcp/oauth_provider.py rather than
importing it — that module pulls in the `mcp` SDK, which isn't (and
shouldn't be) installed in this main test venv. Tests seed Redis with the
same JSON shape oauth_provider.py's authorize() would have written, matching
the precedent in test_connections_verify_cache.py for hitting a real local
Redis in tests (not mocked).
"""

import json
import time
import uuid
from datetime import timedelta

import pytest

from api.core.config import settings
from api.models.persons import Person
from api.repos import mcp_oauth as repo
from api.repos import persons as persons_repo

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
async def _clear_redis():
    import api.core.redis as redis_module

    redis_module._client = None
    redis = await redis_module.get_redis()
    yield
    async for key in redis.scan_iter("finos:mcp_oauth_*"):
        await redis.delete(key)
    await redis_module.close_redis()


@pytest.fixture
async def person(db_session):
    p = Person(id=uuid.uuid4(), name="Test")
    db_session.add(p)
    await db_session.commit()
    return p


async def _auth_headers(db_session, person) -> dict:
    """These routes accept whatever get_person_id resolves — an mcp_token is
    the simplest credential to drive from a test client (no session-cookie
    machinery needed); the routes don't care which of the three auth paths
    supplied the person_id, only that one did."""
    token = await persons_repo.ensure_mcp_token(db_session, person.id)
    return {"Authorization": f"Bearer {token}"}


async def _seed_pending(request_id: str, **overrides) -> dict:
    import api.core.redis as redis_module

    redis = await redis_module.get_redis()
    bundle = {
        "client_id": "client-1",
        "client_name": "claude.ai",
        "state": "xyz",
        "scopes": ["finos:read"],
        "code_challenge": "challenge-value",
        "redirect_uri": "https://claude.ai/api/mcp/callback",
        "redirect_uri_provided_explicitly": True,
        "resource": f"{settings.public_base_url}/mcp",
        **overrides,
    }
    await redis.set(f"finos:mcp_oauth_pending:{request_id}", json.dumps(bundle), ex=300)
    return bundle


async def test_get_pending_authorization(client, db_session, person):
    request_id = "req-1"
    await _seed_pending(request_id)

    r = await client.get(f"/v1/mcp/oauth/pending/{request_id}", headers=await _auth_headers(db_session, person))
    assert r.status_code == 200
    assert r.json() == {"client_name": "claude.ai", "scopes": ["finos:read"]}


async def test_get_pending_authorization_missing_404s(client, db_session, person):
    r = await client.get(
        "/v1/mcp/oauth/pending/does-not-exist", headers=await _auth_headers(db_session, person)
    )
    assert r.status_code == 404


async def test_approve_mints_code_and_redirect(client, db_session, person):
    request_id = "req-2"
    await _seed_pending(request_id)
    headers = await _auth_headers(db_session, person)

    r = await client.post(f"/v1/mcp/oauth/pending/{request_id}/approve", headers=headers)
    assert r.status_code == 200
    redirect_uri = r.json()["redirect_uri"]
    assert redirect_uri.startswith("https://claude.ai/api/mcp/callback?")
    assert "code=" in redirect_uri
    assert "state=xyz" in redirect_uri

    # pending request is single-use
    r2 = await client.get(f"/v1/mcp/oauth/pending/{request_id}", headers=headers)
    assert r2.status_code == 404

    # the code in Redis carries this person as `subject`
    code = redirect_uri.split("code=")[1].split("&")[0]
    import api.core.redis as redis_module

    redis = await redis_module.get_redis()
    raw = await redis.get(f"finos:mcp_oauth_code:{code}")
    assert raw is not None
    data = json.loads(raw)
    assert data["subject"] == str(person.id)
    assert data["client_id"] == "client-1"
    assert data["expires_at"] > time.time()


async def test_approve_is_single_use(client, db_session, person):
    request_id = "req-3"
    await _seed_pending(request_id)
    headers = await _auth_headers(db_session, person)

    r1 = await client.post(f"/v1/mcp/oauth/pending/{request_id}/approve", headers=headers)
    assert r1.status_code == 200

    r2 = await client.post(f"/v1/mcp/oauth/pending/{request_id}/approve", headers=headers)
    assert r2.status_code == 404


async def test_deny_returns_error_redirect(client, db_session, person):
    request_id = "req-4"
    await _seed_pending(request_id)

    r = await client.post(
        f"/v1/mcp/oauth/pending/{request_id}/deny", headers=await _auth_headers(db_session, person)
    )
    assert r.status_code == 200
    redirect_uri = r.json()["redirect_uri"]
    assert "error=access_denied" in redirect_uri
    assert "state=xyz" in redirect_uri


async def test_grants_list_and_revoke(client, db_session, person):
    await repo.create_client(
        db_session, client_id="client-1", client_name="claude.ai",
        redirect_uris=["https://claude.ai/cb"], token_endpoint_auth_method="none",
    )
    grant = await repo.create_grant(
        db_session, client_id="client-1", person_id=person.id, scopes="finos:read",
        access_token_ttl=timedelta(hours=1), refresh_token_ttl=timedelta(days=30),
    )
    headers = await _auth_headers(db_session, person)

    r = await client.get("/v1/mcp/oauth/grants", headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert len(body) == 1
    assert body[0]["client_name"] == "claude.ai"
    assert body[0]["revoked_at"] is None

    r = await client.post(f"/v1/mcp/oauth/grants/{grant.id}/revoke", headers=headers)
    assert r.status_code == 200

    await db_session.refresh(grant)
    assert grant.revoked_at is not None


async def test_revoke_is_scoped_to_owner(client, db_session, person):
    other = Person(id=uuid.uuid4(), name="Other")
    db_session.add(other)
    await db_session.commit()

    await repo.create_client(
        db_session, client_id="client-1", client_name="claude.ai",
        redirect_uris=["https://claude.ai/cb"], token_endpoint_auth_method="none",
    )
    grant = await repo.create_grant(
        db_session, client_id="client-1", person_id=other.id, scopes="finos:read",
        access_token_ttl=timedelta(hours=1), refresh_token_ttl=timedelta(days=30),
    )

    r = await client.post(
        f"/v1/mcp/oauth/grants/{grant.id}/revoke", headers=await _auth_headers(db_session, person)
    )
    assert r.status_code == 404

    await db_session.refresh(grant)
    assert grant.revoked_at is None
