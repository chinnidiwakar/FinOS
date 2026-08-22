"""
Per-user SMS ingest token tests.

Covers:
  - resolve_account scopes to a person (two people, same last4 → no leak)
  - repo helpers: mint is stable, rotate changes the token, lookup by token
  - _resolve_ingest_person: token match → person, global-key fallback → None,
    bad/missing key → 401
"""

import uuid

import pytest
import pytest_asyncio
from fastapi import HTTPException

from api.core.config import settings
from api.models.holdings import Holding
from api.models.persons import Person
from api.repos import persons as persons_repo
from api.routes.v1.ingest import _resolve_ingest_person
from api.services.account_resolver import resolve_account

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def two_people_same_last4(db_session):
    """Two persons each owning a credit card ending 1234."""
    out = []
    for name in ("Alice", "Bob"):
        person = Person(id=uuid.uuid4(), name=name)
        db_session.add(person)
        holding = Holding(
            id=uuid.uuid4(), person_id=person.id, holding_type="credit_card",
            nickname=f"{name} CC", institution="HDFC", currency="INR",
            is_asset=False, metadata_={"last4": "1234"},
        )
        db_session.add(holding)
        out.append((person, holding))
    await db_session.commit()
    return out


# ── resolver scoping ──────────────────────────────────────────────────────────

async def test_resolve_account_scopes_to_person(db_session, two_people_same_last4):
    (alice, alice_cc), (bob, bob_cc) = two_people_same_last4

    assert await resolve_account(db_session, "1234", "cc", person_id=alice.id) == alice_cc.id
    assert await resolve_account(db_session, "1234", "cc", person_id=bob.id) == bob_cc.id


async def test_resolve_account_unscoped_ambiguous_returns_none(db_session, two_people_same_last4):
    # Legacy path (no person): two holdings share the last4 → ambiguous.
    # Guessing here books one person's transaction onto another's account,
    # so the resolver must refuse and let the unresolved flow surface it.
    assert await resolve_account(db_session, "1234", "cc") is None


async def test_resolve_account_ambiguous_within_person_returns_none(db_session):
    # One person, two savings accounts at different banks sharing a suffix →
    # refuse to guess; an institution hint disambiguates.
    person = Person(id=uuid.uuid4(), name="Frank")
    db_session.add(person)
    axis = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Axis SB", institution="Axis Bank", currency="INR",
        is_asset=True, metadata_={"account_number": "9910005678"},
    )
    hdfc = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="HDFC SB", institution="HDFC Bank", currency="INR",
        is_asset=True, metadata_={"account_number": "3320005678"},
    )
    db_session.add_all([axis, hdfc])
    await db_session.commit()

    assert await resolve_account(db_session, "5678", "savings", person_id=person.id) is None
    assert await resolve_account(
        db_session, "5678", "savings", person_id=person.id, institution="axis"
    ) == axis.id


async def test_resolve_account_person_without_holding(db_session, two_people_same_last4):
    stranger = Person(id=uuid.uuid4(), name="Carol")
    db_session.add(stranger)
    await db_session.commit()
    # Carol has no holding → must not leak Alice/Bob's card.
    assert await resolve_account(db_session, "1234", "cc", person_id=stranger.id) is None


# ── repo helpers ──────────────────────────────────────────────────────────────

async def test_ensure_token_is_stable_then_rotate_changes_it(db_session):
    person = Person(id=uuid.uuid4(), name="Dave")
    db_session.add(person)
    await db_session.commit()

    t1 = await persons_repo.ensure_sms_token(db_session, person.id)
    assert t1 and len(t1) >= 32
    assert await persons_repo.ensure_sms_token(db_session, person.id) == t1  # stable

    t2 = await persons_repo.rotate_sms_token(db_session, person.id)
    assert t2 != t1
    assert await persons_repo.get_by_sms_token(db_session, t2) == person
    assert await persons_repo.get_by_sms_token(db_session, t1) is None      # old key dead
    assert await persons_repo.get_by_sms_token(db_session, "nope") is None


# ── ingest auth ───────────────────────────────────────────────────────────────

async def test_resolve_ingest_person_token_match(db_session):
    person = Person(id=uuid.uuid4(), name="Eve")
    db_session.add(person)
    await db_session.commit()
    token = await persons_repo.ensure_sms_token(db_session, person.id)

    assert await _resolve_ingest_person(db_session, token) == person.id


async def test_resolve_ingest_person_global_fallback(db_session, monkeypatch):
    monkeypatch.setattr(settings, "sms_ingest_api_key", "legacy-global-key")
    # Unknown-as-token but equals the global key → legacy path (person from holding)
    assert await _resolve_ingest_person(db_session, "legacy-global-key") is None


async def test_resolve_ingest_person_rejects_bad_and_missing(db_session, monkeypatch):
    monkeypatch.setattr(settings, "sms_ingest_api_key", "legacy-global-key")
    with pytest.raises(HTTPException) as e1:
        await _resolve_ingest_person(db_session, "garbage")
    assert e1.value.status_code == 401
    with pytest.raises(HTTPException) as e2:
        await _resolve_ingest_person(db_session, None)
    assert e2.value.status_code == 401
