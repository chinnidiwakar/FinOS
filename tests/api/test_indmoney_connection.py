"""
Tests for the IndMoney provider (per-profile connections framework):
  - provider registry + PKCE authorize-URL building
  - oauth.refresh_access_token request shape
  - oauth.verify_refresh_token persists rotated tokens (2026-08-06 live bug)
  - indmoney_mcp._parse_tool_result unwraps the real double-encoded response
    shape (2026-08-06 live bug)
  - sync_indmoney_connection: holdings sync + refresh_token rotation persisted
    *before* any downstream step that can fail (2026-08-06 live bug)
  - run_indmoney_networth_job: per-connection failure isolation
"""

import uuid

import httpx
import pytest
import pytest_asyncio

from api.core import crypto
from api.core.config import settings
from api.repos import connections as repo
from api.services.connections import oauth
from api.services.connections.providers import get_provider
from api.services.indmoney_mcp import _parse_tool_result
from api.services.indmoney_networth_sync import run_indmoney_networth_job, sync_indmoney_connection

_TEST_KEY = "FLyPp8OENQgRu5DXhTGqMQ75-6gwoFvl9cH5OT91muk="


@pytest.fixture(autouse=True)
def _encryption_key(monkeypatch):
    monkeypatch.setattr(settings, "encryption_key", _TEST_KEY)
    crypto._fernet.cache_clear()
    yield
    crypto._fernet.cache_clear()


@pytest.fixture(autouse=True)
def _configured_indmoney(monkeypatch):
    monkeypatch.setattr(settings, "indmoney_oauth_client_id", "cid")
    monkeypatch.setattr(settings, "indmoney_oauth_client_secret", "secret")


# ── provider registry ───────────────────────────────────────────────────────

def test_indmoney_provider_registered():
    p = get_provider("indmoney")
    assert p is not None
    assert p.capability == "indmoney_networth_sync"
    assert p.scopes == ["portfolio:read"]
    assert p.use_pkce is True
    assert p.auth_uri == "https://mcp.indmoney.com/authorize"
    assert p.token_uri == "https://mcp.indmoney.com/token"


def test_build_authorize_url_uses_pkce_for_indmoney():
    p = get_provider("indmoney")
    url, code_verifier = oauth.build_authorize_url(p, "https://x/callback", "the-state")
    assert url.startswith("https://mcp.indmoney.com/authorize?")
    assert "code_challenge=" in url
    assert "code_challenge_method=S256" in url
    assert code_verifier is not None
    assert len(code_verifier) > 20  # secrets.token_urlsafe(64) — not a stub value


@pytest.mark.asyncio
async def test_refresh_access_token_sends_refresh_grant(monkeypatch):
    captured = {}

    class FakeResponse:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"access_token": "new-access", "refresh_token": "rotated-refresh"}

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            pass

        async def post(self, url, data):
            captured["url"] = url
            captured["data"] = data
            return FakeResponse()

    monkeypatch.setattr(httpx, "AsyncClient", lambda timeout=None: FakeClient())

    p = get_provider("indmoney")
    result = await oauth.refresh_access_token(p, "old-refresh")

    assert result == {"access_token": "new-access", "refresh_token": "rotated-refresh"}
    assert captured["url"] == "https://mcp.indmoney.com/token"
    assert captured["data"]["grant_type"] == "refresh_token"
    assert captured["data"]["refresh_token"] == "old-refresh"
    assert captured["data"]["client_id"] == "cid"


# ── MCP response parsing ─────────────────────────────────────────────────────

class _FakeTextBlock:
    def __init__(self, text):
        self.type = "text"
        self.text = text


class _FakeToolResult:
    def __init__(self, *, structuredContent=None, content=None, isError=False):
        self.structuredContent = structuredContent
        self.content = content or []
        self.isError = isError


def test_parse_tool_result_unwraps_real_double_encoded_shape():
    """Real IndMoney response (2026-08-06): structuredContent = {"result": "<json string>"},
    not the flat {"holdings": [...]} originally assumed."""
    import json

    inner = json.dumps({"holdings": [{"investment_code": "120723", "investment": "Amazon.com, Inc."}]})
    result = _FakeToolResult(structuredContent={"result": inner})

    holdings = _parse_tool_result(result)
    assert holdings == [{"investment_code": "120723", "investment": "Amazon.com, Inc."}]


def test_parse_tool_result_handles_flat_holdings_dict():
    result = _FakeToolResult(structuredContent={"holdings": [{"investment_code": "AAPL"}]})
    assert _parse_tool_result(result) == [{"investment_code": "AAPL"}]


def test_parse_tool_result_raises_on_tool_error():
    result = _FakeToolResult(isError=True, content=[_FakeTextBlock("boom")])
    with pytest.raises(RuntimeError, match="indmoney MCP tool error"):
        _parse_tool_result(result)


# ── verify_refresh_token persistence ─────────────────────────────────────────

@pytest.mark.asyncio
async def test_verify_refresh_token_persists_rotated_token(monkeypatch, db_session):
    from api.models.persons import Person

    person = Person(id=uuid.uuid4(), name="A")
    db_session.add(person)
    await db_session.commit()

    conn = await repo.upsert(
        db_session, person_id=person.id, provider="indmoney",
        external_account="indmoney", refresh_token="stale-refresh",
    )

    class FakeResponse:
        status_code = 200

        def json(self):
            return {"access_token": "x", "refresh_token": "rotated-by-verify"}

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            pass

        async def post(self, url, data):
            assert data["refresh_token"] == "stale-refresh"
            return FakeResponse()

    monkeypatch.setattr(httpx, "AsyncClient", lambda timeout=None: FakeClient())

    valid = await oauth.verify_refresh_token(get_provider("indmoney"), conn, db_session)

    assert valid is True
    refreshed = await repo.get(db_session, person.id, conn.id)
    assert repo.refresh_token_of(refreshed) == "rotated-by-verify"


# ── sync job ─────────────────────────────────────────────────────────────────

@pytest_asyncio.fixture
async def person(db_session):
    from api.models.persons import Person

    p = Person(id=uuid.uuid4(), name="A")
    db_session.add(p)
    await db_session.commit()
    return p


@pytest.mark.asyncio
async def test_sync_indmoney_connection_persists_rotated_refresh_token(monkeypatch, db_session, person):
    conn = await repo.upsert(
        db_session, person_id=person.id, provider="indmoney",
        external_account="indmoney", refresh_token="old-refresh",
    )

    async def fake_refresh(provider, refresh_token):
        assert refresh_token == "old-refresh"
        return {"access_token": "fresh-access", "refresh_token": "rotated-refresh"}

    async def fake_fetch(access_token):
        assert access_token == "fresh-access"
        return [{
            "investment_code": "AAPL", "investment": "Apple Inc",
            "market_value": 1000, "invested_amount": 800,
            "total_units": 5, "unit_price": 200, "total_pnl": 200,
            "pnl_per": 25, "broker": "IndMoney", "assetclass_l2": "Equity",
        }]

    monkeypatch.setattr("api.services.indmoney_networth_sync.oauth.refresh_access_token", fake_refresh)
    monkeypatch.setattr("api.services.indmoney_networth_sync.fetch_us_stock_holdings", fake_fetch)

    result = await sync_indmoney_connection(db_session, conn)

    assert result["created"] == 1
    assert result["total_current"] == 1000.0

    # Refresh token rotation must be persisted, not the original.
    refreshed = await repo.get(db_session, person.id, conn.id)
    assert repo.refresh_token_of(refreshed) == "rotated-refresh"

    from sqlalchemy import select

    from api.models.holdings import Holding

    res = await db_session.execute(
        select(Holding).where(Holding.person_id == person.id, Holding.holding_type == "us_stock")
    )
    holdings = res.scalars().all()
    assert len(holdings) == 1
    assert holdings[0].metadata_["investment_code"] == "AAPL"


@pytest.mark.asyncio
async def test_run_indmoney_networth_job_isolates_per_connection_failures(monkeypatch, db_session, person):
    from api.models.persons import Person

    person_b = Person(id=uuid.uuid4(), name="B")
    db_session.add(person_b)
    await db_session.commit()

    good_conn = await repo.upsert(
        db_session, person_id=person.id, provider="indmoney",
        external_account="indmoney", refresh_token="good-refresh",
    )
    bad_conn = await repo.upsert(
        db_session, person_id=person_b.id, provider="indmoney",
        external_account="indmoney", refresh_token="bad-refresh",
    )

    async def fake_refresh(provider, refresh_token):
        if refresh_token == "bad-refresh":
            raise RuntimeError("token revoked")
        return {"access_token": "fresh-access", "refresh_token": "good-refresh-rotated"}

    async def fake_fetch(access_token):
        return []

    monkeypatch.setattr("api.services.indmoney_networth_sync.oauth.refresh_access_token", fake_refresh)
    monkeypatch.setattr("api.services.indmoney_networth_sync.fetch_us_stock_holdings", fake_fetch)

    class FakeSessionLocal:
        def __call__(self):
            return self

        async def __aenter__(self):
            return db_session

        async def __aexit__(self, *a):
            pass

    monkeypatch.setattr("api.core.database.AsyncSessionLocal", FakeSessionLocal())

    await run_indmoney_networth_job()

    good = await repo.get(db_session, person.id, good_conn.id)
    bad = await repo.get(db_session, person_b.id, bad_conn.id)

    assert good.status == "active"
    assert good.last_error is None
    assert bad.status == "error"
    assert "token revoked" in bad.last_error


@pytest.mark.asyncio
async def test_rotated_refresh_token_persists_even_when_fetch_fails(monkeypatch, db_session, person):
    """Regression for the 2026-08-06 live bug: a downstream failure (the MCP
    parsing bug) must not lose the refresh_token IndMoney already rotated —
    otherwise the connection is silently orphaned and needs a full reconnect."""
    conn = await repo.upsert(
        db_session, person_id=person.id, provider="indmoney",
        external_account="indmoney", refresh_token="old-refresh",
    )

    async def fake_refresh(provider, refresh_token):
        return {"access_token": "fresh-access", "refresh_token": "rotated-refresh"}

    async def fake_fetch(access_token):
        raise RuntimeError("simulated downstream parsing failure")

    monkeypatch.setattr("api.services.indmoney_networth_sync.oauth.refresh_access_token", fake_refresh)
    monkeypatch.setattr("api.services.indmoney_networth_sync.fetch_us_stock_holdings", fake_fetch)

    with pytest.raises(RuntimeError, match="simulated downstream parsing failure"):
        await sync_indmoney_connection(db_session, conn)

    refreshed = await repo.get(db_session, person.id, conn.id)
    assert repo.refresh_token_of(refreshed) == "rotated-refresh"
