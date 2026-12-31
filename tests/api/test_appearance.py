"""Admin master control for whether users may switch theme."""

import uuid

import pytest

from api.core.deps import _require_admin_dep
from api.main import app
from api.models.persons import Person
from api.routes.v1.appearance import is_theme_switching_enabled

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def admin(db_session):
    person = Person(id=uuid.uuid4(), name="Admin", email="admin@example.com", role="admin")
    db_session.add(person)
    await db_session.commit()
    app.dependency_overrides[_require_admin_dep] = lambda: person
    yield person
    app.dependency_overrides.pop(_require_admin_dep, None)


async def test_theme_switching_defaults_to_enabled(client, db_session):
    assert await is_theme_switching_enabled(db_session) is True
    resp = await client.get("/v1/appearance")
    assert resp.status_code == 200
    assert resp.json() == {"theme_switching_enabled": True}


async def test_admin_can_disable_and_reenable_theme_switching(client, admin):
    off = await client.patch("/v1/appearance", json={"theme_switching_enabled": False})
    assert off.status_code == 200
    assert off.json() == {"theme_switching_enabled": False}

    public = await client.get("/v1/appearance")
    assert public.status_code == 200
    assert public.json()["theme_switching_enabled"] is False

    on = await client.patch("/v1/appearance", json={"theme_switching_enabled": True})
    assert on.status_code == 200
    assert on.json()["theme_switching_enabled"] is True


async def test_non_admin_cannot_change_theme_switching(client):
    resp = await client.patch("/v1/appearance", json={"theme_switching_enabled": False})
    assert resp.status_code in (401, 403)
