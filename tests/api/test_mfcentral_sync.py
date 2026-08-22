"""
sync_mfcentral end-to-end (mocked fetch_via_token, real transform+merge+
upsert) — uses the same real captured getportfolio payload as
tests/sync/test_mfcentral_sync.py.

Token-only since 2026-08-06 — the OTP + Playwright automation fallback was
dropped (proven both fragile and unnecessary; see CLAUDE.md), so
sync_mfcentral() now requires a stored Bearer token and returns a clean
"reconnect via the app" error when none is on file or it's rejected.
"""

import json
import uuid
from pathlib import Path

import pytest
import pytest_asyncio

from api.models.persons import Person
from api.repos import connector_settings as repo
from sync.mfcentral_sync import sync_mfcentral

pytestmark = pytest.mark.asyncio

_FIXTURE = Path(__file__).parent.parent / "fixtures" / "mfcentral_getportfolio_response.json"


@pytest.fixture
def real_portfolio_response():
    return json.loads(_FIXTURE.read_text())


@pytest_asyncio.fixture
async def person_with_stored_token(db_session):
    person = Person(id=uuid.uuid4(), name="TokenTest")
    db_session.add(person)
    await db_session.commit()
    await repo.set_many(db_session, person.id, "mfcentral", {
        "pan":          "PANXYZ789K",
        "bearer_token": "fake.jwt.token",
        "req_id":       "1902404498",
        "mobile":       "+919812340001",
    })
    return person


async def test_sync_mfcentral_creates_holdings_from_real_payload(
    db_session, person_with_stored_token, real_portfolio_response, monkeypatch,
):
    async def _fake_token_fetch(pan, mobile, token, req_id):
        assert pan == "PANXYZ789K"
        assert mobile == "+919812340001"
        assert token == "fake.jwt.token"
        assert req_id == "1902404498"
        return {"ok": True, "data": real_portfolio_response}

    monkeypatch.setattr("api.services.mfcentral_token.fetch_via_token", _fake_token_fetch)

    result = await sync_mfcentral(db_session, person_with_stored_token.id)

    assert result["ok"] is True
    # 13 rows, 2 share an ISIN (Nippon Liquid) → 12 distinct holdings created.
    assert result["created"] == 12
    assert result["updated"] == 0


async def test_sync_mfcentral_missing_credentials(db_session):
    person = Person(id=uuid.uuid4(), name="NoCreds")
    db_session.add(person)
    await db_session.commit()

    result = await sync_mfcentral(db_session, person.id)

    assert result["ok"] is False
    assert "not configured" in result["msg"]


async def test_sync_mfcentral_no_token_asks_to_reconnect(db_session):
    person = Person(id=uuid.uuid4(), name="PanOnly")
    db_session.add(person)
    await db_session.commit()
    # pan configured, but never connected via the mobile WebView — no token.
    await repo.set_many(db_session, person.id, "mfcentral", {"pan": "PANXYZ789K"})

    result = await sync_mfcentral(db_session, person.id)

    assert result["ok"] is False
    assert "reconnect" in result["msg"].lower()


async def test_sync_mfcentral_rejected_token_clears_it_and_asks_to_reconnect(
    db_session, person_with_stored_token, monkeypatch,
):
    async def _fake_token_fetch(pan, mobile, token, req_id):
        return {"ok": False, "msg": "Stored token rejected — HTTP 401"}

    monkeypatch.setattr("api.services.mfcentral_token.fetch_via_token", _fake_token_fetch)

    result = await sync_mfcentral(db_session, person_with_stored_token.id)

    assert result["ok"] is False
    assert "reconnect" in result["msg"].lower()

    # The rejected token must not linger — its presence is what
    # GET /connectors/mfcentral reports as "connected" to the app, so a
    # stale one would silently lie about status.
    assert await repo.get(db_session, person_with_stored_token.id, "mfcentral", "bearer_token") is None
    assert await repo.get(db_session, person_with_stored_token.id, "mfcentral", "req_id") is None
    assert await repo.get(db_session, person_with_stored_token.id, "mfcentral", "mobile") is None
    # pan is untouched by this cleanup.
    assert await repo.get(db_session, person_with_stored_token.id, "mfcentral", "pan") == "PANXYZ789K"
