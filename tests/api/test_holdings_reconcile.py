"""
Adding a holding may resolve an existing backlog of unresolved_account ingest
events (e.g. via the "Suggested accounts" card on /accounts) — covers:
  - _holding_last4: derives the match key resolve_account() would use
  - post_holding: never fails account creation when reconciliation can't run
    (no active Gmail connection) — reconciled stays None
"""

import uuid

import pytest
import pytest_asyncio

from api.models.persons import Person
from api.routes.v1.holdings import _holding_last4, post_holding
from api.schemas.holdings import HoldingCreate

pytestmark = pytest.mark.asyncio


def test_holding_last4_explicit():
    assert _holding_last4({"last4": "5008"}) == "5008"


def test_holding_last4_from_account_number():
    assert _holding_last4({"account_number": "0123456789"}) == "6789"


def test_holding_last4_prefers_explicit_over_account_number():
    assert _holding_last4({"last4": "1111", "account_number": "0123456789"}) == "1111"


def test_holding_last4_missing_returns_none():
    assert _holding_last4({}) is None


def test_holding_last4_short_account_number_ignored():
    assert _holding_last4({"account_number": "12"}) is None


@pytest_asyncio.fixture
async def person(db_session):
    p = Person(id=uuid.uuid4(), name="Test")
    db_session.add(p)
    await db_session.commit()
    return p


async def test_post_holding_without_gmail_connection_skips_reconcile(db_session, person):
    """No active google connection for this person — reconcile is skipped,
    not an error, and the holding is still created normally."""
    body = HoldingCreate(
        holding_type="credit_card", nickname="Amazon Pay ICICI",
        institution="ICICI Bank", metadata={"last4": "5008"},
    )
    result = await post_holding(body, db_session, person.id)
    assert result.nickname == "Amazon Pay ICICI"
    assert result.reconciled is None


async def test_post_holding_without_last4_skips_reconcile(db_session, person):
    """No last4/account_number in metadata at all — nothing to reconcile against."""
    body = HoldingCreate(holding_type="other", nickname="Misc", metadata={})
    result = await post_holding(body, db_session, person.id)
    assert result.reconciled is None


async def test_try_reconcile_unpacks_tuple_from_reconcile_unresolved(db_session, person, monkeypatch):
    """reconcile_unresolved returns (counts, remaining); _try_reconcile must unpack it."""
    from types import SimpleNamespace
    from api.routes.v1 import holdings as holdings_route

    async def fake_list_for_person(db, pid):
        return [SimpleNamespace(provider="google", status="active")]

    async def fake_reconcile_unresolved(db, client, pid, *, last4=None):
        return {"inserted": 2, "merged": 1, "skipped": 3}, 0

    monkeypatch.setattr(holdings_route.connections_repo, "list_for_person", fake_list_for_person)
    monkeypatch.setattr(holdings_route, "build_client_for_connection", lambda conn: object())
    monkeypatch.setattr(holdings_route, "reconcile_unresolved", fake_reconcile_unresolved)

    recovered = await holdings_route._try_reconcile(db_session, person.id, {"last4": "4163"})
    assert recovered == 3
