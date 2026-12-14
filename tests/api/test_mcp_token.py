"""
MCP token tests.

Covers:
  - repo helpers: mint is stable, rotate changes the token, lookup by token
  - get_person_id resolves `Authorization: Bearer <mcp_token>` → the right
    person, with no way to cross into another person's data (unlike the
    legacy api_key + X-Person-ID path, the token alone is the identity)
  - every MCP-token-authenticated request is written to audit_events
"""

import uuid

import pytest
import pytest_asyncio
from sqlalchemy import select

from api.models.audit import AuditEvent
from api.models.holdings import Holding
from api.models.persons import Person
from api.repos import persons as persons_repo

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def two_people(db_session):
    out = []
    for name in ("Alice", "Bob"):
        person = Person(id=uuid.uuid4(), name=name)
        db_session.add(person)
        holding = Holding(
            id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
            nickname=f"{name} SB", institution="HDFC", currency="INR",
            is_asset=True, metadata_={"account_number": "1111"},
        )
        db_session.add(holding)
        out.append(person)
    await db_session.commit()
    return out


# ── repo helpers ──────────────────────────────────────────────────────────────

async def test_ensure_token_is_stable_then_rotate_changes_it(db_session):
    person = Person(id=uuid.uuid4(), name="Dave")
    db_session.add(person)
    await db_session.commit()

    t1 = await persons_repo.ensure_mcp_token(db_session, person.id)
    assert t1 and len(t1) >= 32
    assert await persons_repo.ensure_mcp_token(db_session, person.id) == t1  # stable

    t2 = await persons_repo.rotate_mcp_token(db_session, person.id)
    assert t2 != t1
    assert await persons_repo.get_by_mcp_token(db_session, t2) == person
    assert await persons_repo.get_by_mcp_token(db_session, t1) is None      # old key dead
    assert await persons_repo.get_by_mcp_token(db_session, "nope") is None


async def test_sms_and_mcp_tokens_are_independent(db_session):
    """A person's SMS token and MCP token are different secrets — rotating
    one must not affect the other."""
    person = Person(id=uuid.uuid4(), name="Erin")
    db_session.add(person)
    await db_session.commit()

    sms = await persons_repo.ensure_sms_token(db_session, person.id)
    mcp = await persons_repo.ensure_mcp_token(db_session, person.id)
    assert sms != mcp

    await persons_repo.rotate_mcp_token(db_session, person.id)
    assert await persons_repo.get_by_sms_token(db_session, sms) == person


# ── HTTP-layer auth + person scoping ───────────────────────────────────────────

async def test_mcp_token_authenticates_and_scopes_to_owner(client, db_session, two_people):
    alice, bob = two_people
    alice_token = await persons_repo.ensure_mcp_token(db_session, alice.id)
    bob_token = await persons_repo.ensure_mcp_token(db_session, bob.id)

    r = await client.get(
        "/v1/holdings", headers={"Authorization": f"Bearer {alice_token}"}
    )
    assert r.status_code == 200
    names = {h["nickname"] for h in r.json()}
    assert names == {"Alice SB"}

    r = await client.get(
        "/v1/holdings", headers={"Authorization": f"Bearer {bob_token}"}
    )
    assert r.status_code == 200
    names = {h["nickname"] for h in r.json()}
    assert names == {"Bob SB"}


async def test_mcp_token_cannot_be_paired_with_a_different_person_id(client, db_session, two_people):
    """Unlike the legacy api_key + X-Person-ID path, an mcp_token is
    self-contained identity — an X-Person-ID header alongside it must be
    ignored, not honored."""
    alice, bob = two_people
    alice_token = await persons_repo.ensure_mcp_token(db_session, alice.id)

    r = await client.get(
        "/v1/holdings",
        headers={"Authorization": f"Bearer {alice_token}", "X-Person-ID": str(bob.id)},
    )
    assert r.status_code == 200
    names = {h["nickname"] for h in r.json()}
    assert names == {"Alice SB"}   # still Alice, not Bob


async def test_unknown_bearer_token_rejected(client):
    r = await client.get("/v1/holdings", headers={"Authorization": "Bearer garbage"})
    assert r.status_code == 401


async def test_mcp_call_is_audit_logged(client, db_session):
    person = Person(id=uuid.uuid4(), name="Frank")
    db_session.add(person)
    await db_session.commit()
    token = await persons_repo.ensure_mcp_token(db_session, person.id)

    r = await client.get("/v1/dashboard/summary", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200

    result = await db_session.execute(
        select(AuditEvent).where(AuditEvent.event_type == "mcp_call", AuditEvent.person_id == person.id)
    )
    events = list(result.scalars())
    assert len(events) == 1
    assert events[0].payload == {"method": "GET", "path": "/v1/dashboard/summary"}
    assert events[0].actor == "mcp"


async def test_mcp_token_is_read_only(client, db_session):
    person = Person(id=uuid.uuid4(), name="Grace")
    db_session.add(person)
    await db_session.commit()
    token = await persons_repo.ensure_mcp_token(db_session, person.id)

    r = await client.post(
        "/v1/holdings",
        headers={"Authorization": f"Bearer {token}"},
        json={"holding_type": "savings_account", "nickname": "Test"},
    )
    assert r.status_code == 403


async def test_disabled_person_mcp_token_rejected(client, db_session):
    person = Person(id=uuid.uuid4(), name="Heidi", is_active=False)
    db_session.add(person)
    await db_session.commit()
    token = await persons_repo.ensure_mcp_token(db_session, person.id)

    r = await client.get("/v1/holdings", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 403
