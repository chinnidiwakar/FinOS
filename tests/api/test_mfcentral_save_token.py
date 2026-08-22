"""
PUT /v1/connectors/mfcentral/token — 2026-08-07 regression coverage.

Previously this route stored whatever token/reqId/mobile it was handed and
unconditionally reported success, with zero verification that the token
actually worked against MFCentral. A stale WebView session (or an
anti-bot-rejected request) would get stored and reported "connected," and
the user had no way to know a reconnect had actually failed until the next
scheduled sync silently errored the next day. Fixed to verify via a real
fetch_via_token() call before reporting success, clearing the token on
verification failure rather than leaving a known-dead one on file.
"""

import uuid

import httpx
import pytest
import pytest_asyncio
from fastapi import HTTPException

from api.models.persons import Person
from api.repos import connector_settings as repo
from api.routes.v1.connectors import MFCentralTokenRequest, mfcentral_save_token

pytestmark = pytest.mark.asyncio

_RealAsyncClient = httpx.AsyncClient


def _canned_response(request: httpx.Request) -> httpx.Response:
    auth = request.headers.get("authorization", "")
    if auth == "Bearer valid-token":
        return httpx.Response(200, json={"data": [{"schemes": [{"isin": "INF000A00000"}]}]})
    if auth == "Bearer dead-token":
        return httpx.Response(401, json={"message": "token expired"})
    return httpx.Response(500)


@pytest.fixture(autouse=True)
def _patch_httpx_client(monkeypatch):
    transport = httpx.MockTransport(_canned_response)
    monkeypatch.setattr(
        httpx, "AsyncClient",
        lambda *a, **kw: _RealAsyncClient(*a, transport=transport, **kw),
    )


@pytest_asyncio.fixture
async def person(db_session):
    p = Person(id=uuid.uuid4(), name="Test")
    db_session.add(p)
    await db_session.commit()
    return p


async def test_save_token_verifies_and_reports_success(db_session, person):
    await repo.set_many(db_session, person.id, "mfcentral", {"pan": "PANXYZ789K", "security_answer": "neshi"})

    result = await mfcentral_save_token(
        MFCentralTokenRequest(token="valid-token", req_id="req-1", mobile="+919999999999"),
        person.id, db_session,
    )

    assert result == {"ok": True, "verified": True}
    assert await repo.get(db_session, person.id, "mfcentral", "bearer_token") == "valid-token"


async def test_save_token_rejected_clears_token_and_raises(db_session, person):
    await repo.set_many(db_session, person.id, "mfcentral", {"pan": "PANXYZ789K", "security_answer": "neshi"})

    with pytest.raises(HTTPException) as exc_info:
        await mfcentral_save_token(
            MFCentralTokenRequest(token="dead-token", req_id="req-1", mobile="+919999999999"),
            person.id, db_session,
        )

    assert exc_info.value.status_code == 422
    # Cleared rather than left on file — its mere presence is what
    # /connectors/mfcentral reports as "connected" to the app.
    assert await repo.get(db_session, person.id, "mfcentral", "bearer_token") is None
    assert await repo.get(db_session, person.id, "mfcentral", "req_id") is None
    assert await repo.get(db_session, person.id, "mfcentral", "mobile") is None


async def test_save_token_without_pan_reports_unverified_but_still_stores(db_session, person):
    # No PAN configured yet — can't validate, but the token is still stored
    # (harmless, useful once PAN is set) rather than silently discarded.
    result = await mfcentral_save_token(
        MFCentralTokenRequest(token="valid-token", req_id="req-1", mobile="+919999999999"),
        person.id, db_session,
    )

    assert result["ok"] is True
    assert result["verified"] is False
    assert await repo.get(db_session, person.id, "mfcentral", "bearer_token") == "valid-token"
