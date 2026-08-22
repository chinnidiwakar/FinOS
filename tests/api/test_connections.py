"""
Tests for the per-profile connections (OAuth connectors) framework:
  - crypto round-trip (token encryption at rest)
  - provider registry + authorize URL building
  - repo: encryption boundary, person_id scoping, active-connection filter
"""

import uuid

import pytest
import pytest_asyncio

from api.core import crypto
from api.core.config import settings
from api.repos import connections as repo
from api.services.connections import oauth
from api.services.connections.providers import get_provider, list_providers

# A throwaway Fernet key for the test process.
_TEST_KEY = "FLyPp8OENQgRu5DXhTGqMQ75-6gwoFvl9cH5OT91muk="


@pytest.fixture(autouse=True)
def _encryption_key(monkeypatch):
    monkeypatch.setattr(settings, "encryption_key", _TEST_KEY)
    crypto._fernet.cache_clear()
    yield
    crypto._fernet.cache_clear()


# ── crypto ───────────────────────────────────────────────────────────────────

def test_crypto_round_trip():
    secret = "1//refresh-token-value"
    token = crypto.encrypt(secret)
    assert token != secret               # actually encrypted
    assert crypto.decrypt(token) == secret


def test_crypto_requires_key(monkeypatch):
    monkeypatch.setattr(settings, "encryption_key", "")
    crypto._fernet.cache_clear()
    with pytest.raises(RuntimeError):
        crypto.encrypt("x")


# ── provider registry ──────────────────────────────────────────────────────────

def test_google_provider_registered():
    p = get_provider("google")
    assert p is not None
    assert p.capability == "gmail_ingest"
    assert "https://www.googleapis.com/auth/gmail.modify" in p.scopes
    assert get_provider("nope") is None
    assert any(x.key == "google" for x in list_providers())


def test_build_authorize_url(monkeypatch):
    monkeypatch.setattr(settings, "google_oauth_client_id", "cid.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "google_oauth_client_secret", "secret")
    p = get_provider("google")
    url, code_verifier = oauth.build_authorize_url(p, "https://x/callback", "the-state")
    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert "client_id=cid.apps.googleusercontent.com" in url
    assert "state=the-state" in url
    assert "access_type=offline" in url
    assert "prompt=consent" in url
    # redirect_uri is percent-encoded
    assert "redirect_uri=https%3A%2F%2Fx%2Fcallback" in url
    # Google doesn't use PKCE — no verifier, no challenge params
    assert code_verifier is None
    assert "code_challenge" not in url


def test_provider_is_configured(monkeypatch):
    monkeypatch.setattr(settings, "google_oauth_client_id", "")
    monkeypatch.setattr(settings, "google_oauth_client_secret", "")
    assert get_provider("google").is_configured() is False
    monkeypatch.setattr(settings, "google_oauth_client_id", "a")
    monkeypatch.setattr(settings, "google_oauth_client_secret", "b")
    assert get_provider("google").is_configured() is True


# ── repo (DB) ────────────────────────────────────────────────────────────────

pytestmark_db = pytest.mark.asyncio


@pytest_asyncio.fixture
async def two_people(db_session):
    from api.models.persons import Person

    a = Person(id=uuid.uuid4(), name="A")
    b = Person(id=uuid.uuid4(), name="B")
    db_session.add_all([a, b])
    await db_session.commit()
    return a, b


@pytest.mark.asyncio
async def test_upsert_encrypts_and_scopes(db_session, two_people):
    a, b = two_people

    conn = await repo.upsert(
        db_session, person_id=a.id, provider="google",
        external_account="a@gmail.com", refresh_token="refresh-A",
        access_token="access-A", scopes="gmail.modify",
    )
    # Stored ciphertext is not the plaintext…
    assert conn.refresh_token != "refresh-A"
    # …but decrypts back through the repo helper.
    assert repo.refresh_token_of(conn) == "refresh-A"
    assert repo.access_token_of(conn) == "access-A"

    # Person scoping: B sees nothing, A sees one.
    assert await repo.list_for_person(db_session, b.id) == []
    a_conns = await repo.list_for_person(db_session, a.id)
    assert len(a_conns) == 1

    # get() is person-scoped — B cannot fetch A's connection.
    assert await repo.get(db_session, b.id, conn.id) is None
    assert (await repo.get(db_session, a.id, conn.id)).id == conn.id


@pytest.mark.asyncio
async def test_upsert_is_idempotent_on_reconnect(db_session, two_people):
    a, _ = two_people
    c1 = await repo.upsert(
        db_session, person_id=a.id, provider="google",
        external_account="a@gmail.com", refresh_token="old",
    )
    c2 = await repo.upsert(
        db_session, person_id=a.id, provider="google",
        external_account="a@gmail.com", refresh_token="new",
    )
    assert c1.id == c2.id  # same (person, provider, account) row updated
    assert repo.refresh_token_of(c2) == "new"
    assert len(await repo.list_for_person(db_session, a.id)) == 1


@pytest.mark.asyncio
async def test_list_active_by_provider_filters(db_session, two_people):
    a, b = two_people
    active = await repo.upsert(
        db_session, person_id=a.id, provider="google",
        external_account="a@gmail.com", refresh_token="r",
    )
    paused = await repo.upsert(
        db_session, person_id=b.id, provider="google",
        external_account="b@gmail.com", refresh_token="r",
    )
    await repo.set_auto_sync(db_session, b.id, paused.id, False)

    rows = await repo.list_active_by_provider(db_session, "google")
    ids = {r.id for r in rows}
    assert active.id in ids        # auto_sync + active
    assert paused.id not in ids    # auto_sync off → excluded


@pytest.mark.asyncio
async def test_delete_is_scoped(db_session, two_people):
    a, b = two_people
    conn = await repo.upsert(
        db_session, person_id=a.id, provider="google",
        external_account="a@gmail.com", refresh_token="r",
    )
    # B cannot delete A's connection.
    assert await repo.delete(db_session, b.id, conn.id) is None
    assert await repo.delete(db_session, a.id, conn.id) is not None
    assert await repo.list_for_person(db_session, a.id) == []
