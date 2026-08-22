"""
fetch_via_token — canned-response coverage for the direct-HTTP MFCentral
sync path (no browser — this is the *only* path since the OTP + Playwright
automation fallback was dropped 2026-08-06, proven working live against a
real freshly-harvested token; see CLAUDE.md). Request shape (body fields,
Authorization header) matches what was captured from a real authenticated
getportfolio call — see api/services/mfcentral_token.py's module docstring.
"""

import json

import httpx
import pytest

from api.services.mfcentral_token import fetch_via_token

pytestmark = pytest.mark.asyncio

_RealAsyncClient = httpx.AsyncClient
_captured: dict = {}


def _canned_response(request: httpx.Request) -> httpx.Response:
    _captured["headers"] = dict(request.headers)
    _captured["body"] = request.content

    auth = request.headers.get("authorization", "")
    if auth == "Bearer valid-token":
        return httpx.Response(200, json={"data": [{"schemes": [{"isin": "INF000A00000"}]}]})
    if auth == "Bearer empty-token":
        return httpx.Response(200, json={"data": []})
    if auth == "Bearer expired-token":
        return httpx.Response(401, json={"message": "token expired"})
    return httpx.Response(500)


@pytest.fixture(autouse=True)
def _patch_httpx_client(monkeypatch):
    _captured.clear()
    transport = httpx.MockTransport(_canned_response)
    monkeypatch.setattr(
        httpx, "AsyncClient",
        lambda *a, **kw: _RealAsyncClient(*a, transport=transport, **kw),
    )


async def test_fetch_via_token_success():
    result = await fetch_via_token("PANNUM1234A", "+919999999999", "valid-token", "req-1")
    assert result["ok"] is True
    assert result["data"]["data"][0]["schemes"][0]["isin"] == "INF000A00000"


async def test_fetch_via_token_expired_returns_ok_false():
    result = await fetch_via_token("PANNUM1234A", "+919999999999", "expired-token", "req-1")
    assert result["ok"] is False
    assert "401" in result["msg"]


async def test_fetch_via_token_empty_data_treated_as_failure():
    # A 200 with no holdings is suspicious for an account we know has
    # active funds — treat as "token probably not actually valid" rather
    # than silently reporting zero holdings.
    result = await fetch_via_token("PANNUM1234A", "+919999999999", "empty-token", "req-1")
    assert result["ok"] is False
    assert "no portfolio data" in result["msg"]


async def test_fetch_via_token_sends_expected_request_shape():
    await fetch_via_token("PANXYZ789K", "+919812340001", "tok123", "reqXYZ")

    assert _captured["headers"]["authorization"] == "Bearer tok123"
    assert _captured["headers"]["accept"] == "application/json"
    body = json.loads(_captured["body"])
    assert body["pan"] == "PANXYZ789K"
    assert body["mobile"] == "+919812340001"
    assert body["reqId"] == "reqXYZ"
