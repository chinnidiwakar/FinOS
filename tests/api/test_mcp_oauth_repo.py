"""
Repo-layer tests for api/repos/mcp_oauth.py (the Postgres side of Phase 1's
remote MCP OAuth connector — see docs/ctx/mcp.md). Protocol-level tests that
exercise api/mcp/oauth_provider.py itself live in api/mcp/tests/ and run
under the isolated api/mcp/.venv (the `mcp` SDK isn't, and shouldn't be,
importable from this main test suite — see docs/ctx/mcp.md).
"""

import uuid
from datetime import timedelta

import pytest

from api.models.persons import Person
from api.repos import mcp_oauth as repo

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def person(db_session):
    p = Person(id=uuid.uuid4(), name="Test")
    db_session.add(p)
    await db_session.commit()
    return p


async def test_create_and_lookup_client(db_session):
    client = await repo.create_client(
        db_session,
        client_id="client-1",
        client_name="claude.ai",
        redirect_uris=["https://claude.ai/api/mcp/callback"],
        token_endpoint_auth_method="none",
    )
    assert client.client_secret is None

    fetched = await repo.get_client_by_client_id(db_session, "client-1")
    assert fetched is not None
    assert fetched.client_name == "claude.ai"
    assert fetched.redirect_uris == ["https://claude.ai/api/mcp/callback"]

    assert await repo.get_client_by_client_id(db_session, "nope") is None


async def test_create_grant_and_lookup_by_either_token(db_session, person):
    await repo.create_client(
        db_session, client_id="client-1", client_name="claude.ai",
        redirect_uris=["https://claude.ai/cb"], token_endpoint_auth_method="none",
    )
    grant = await repo.create_grant(
        db_session, client_id="client-1", person_id=person.id, scopes="finos:read",
        access_token_ttl=timedelta(hours=1), refresh_token_ttl=timedelta(days=30),
    )

    by_access = await repo.get_grant_by_access_token(db_session, grant.access_token)
    assert by_access is not None and by_access.id == grant.id

    by_refresh = await repo.get_grant_by_refresh_token(db_session, grant.refresh_token)
    assert by_refresh is not None and by_refresh.id == grant.id

    assert await repo.get_grant_by_access_token(db_session, "garbage") is None
    assert await repo.get_grant_by_access_token(db_session, "") is None


async def test_rotate_grant_tokens_mutates_in_place(db_session, person):
    await repo.create_client(
        db_session, client_id="client-1", client_name="claude.ai",
        redirect_uris=["https://claude.ai/cb"], token_endpoint_auth_method="none",
    )
    grant = await repo.create_grant(
        db_session, client_id="client-1", person_id=person.id, scopes="finos:read",
        access_token_ttl=timedelta(hours=1), refresh_token_ttl=timedelta(days=30),
    )
    old_access, old_refresh, grant_id = grant.access_token, grant.refresh_token, grant.id

    rotated = await repo.rotate_grant_tokens(
        db_session, grant, access_token_ttl=timedelta(hours=1), refresh_token_ttl=timedelta(days=30)
    )

    assert rotated.id == grant_id  # same row — no duplicate "Connected App" entry
    assert rotated.access_token != old_access
    assert rotated.refresh_token != old_refresh
    assert await repo.get_grant_by_access_token(db_session, old_access) is None  # old key dead
    assert await repo.get_grant_by_refresh_token(db_session, old_refresh) is None

    grants = await repo.list_grants_for_person(db_session, person.id)
    assert len(grants) == 1  # rotation didn't create a second row


async def test_revoke_grant(db_session, person):
    await repo.create_client(
        db_session, client_id="client-1", client_name="claude.ai",
        redirect_uris=["https://claude.ai/cb"], token_endpoint_auth_method="none",
    )
    grant = await repo.create_grant(
        db_session, client_id="client-1", person_id=person.id, scopes="finos:read",
        access_token_ttl=timedelta(hours=1), refresh_token_ttl=timedelta(days=30),
    )
    assert grant.revoked_at is None

    await repo.revoke_grant(db_session, grant)
    await db_session.refresh(grant)
    assert grant.revoked_at is not None


async def test_grant_lookup_is_scoped_to_owning_person(db_session):
    alice = Person(id=uuid.uuid4(), name="Alice")
    bob = Person(id=uuid.uuid4(), name="Bob")
    db_session.add_all([alice, bob])
    await db_session.commit()

    await repo.create_client(
        db_session, client_id="client-1", client_name="claude.ai",
        redirect_uris=["https://claude.ai/cb"], token_endpoint_auth_method="none",
    )
    grant = await repo.create_grant(
        db_session, client_id="client-1", person_id=alice.id, scopes="finos:read",
        access_token_ttl=timedelta(hours=1), refresh_token_ttl=timedelta(days=30),
    )

    assert await repo.get_grant_by_id_for_person(db_session, grant.id, alice.id) is not None
    assert await repo.get_grant_by_id_for_person(db_session, grant.id, bob.id) is None


async def test_list_grants_with_client_name(db_session, person):
    await repo.create_client(
        db_session, client_id="client-1", client_name="claude.ai",
        redirect_uris=["https://claude.ai/cb"], token_endpoint_auth_method="none",
    )
    await repo.create_grant(
        db_session, client_id="client-1", person_id=person.id, scopes="finos:read",
        access_token_ttl=timedelta(hours=1), refresh_token_ttl=timedelta(days=30),
    )

    rows = await repo.list_grants_with_client_name_for_person(db_session, person.id)
    assert len(rows) == 1
    grant, client_name = rows[0]
    assert client_name == "claude.ai"
    assert grant.person_id == person.id
