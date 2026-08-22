"""
GET/PUT /v1/connectors/mfcentral — token_connected reflects real state.
"""

import uuid

import pytest
import pytest_asyncio

from api.models.persons import Person
from api.repos import connector_settings as repo
from api.routes.v1.connectors import mfcentral_status, mfcentral_save, MFCentralCredentials

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def person(db_session):
    p = Person(id=uuid.uuid4(), name="Test")
    db_session.add(p)
    await db_session.commit()
    return p


async def test_status_not_configured(db_session, person):
    result = await mfcentral_status(person.id, db_session)
    assert result.configured is False
    assert result.token_connected is False


async def test_status_configured_but_no_token(db_session, person):
    await repo.set_many(db_session, person.id, "mfcentral", {
        "pan": "PANXYZ789K", "security_answer": "neshi",
    })

    result = await mfcentral_status(person.id, db_session)

    assert result.configured is True
    assert result.token_connected is False


async def test_status_token_connected(db_session, person):
    await repo.set_many(db_session, person.id, "mfcentral", {
        "pan": "PANXYZ789K", "security_answer": "neshi",
        "bearer_token": "abc.def.ghi", "req_id": "123", "mobile": "+919999999999",
    })

    result = await mfcentral_status(person.id, db_session)

    assert result.token_connected is True


async def test_save_credentials_preserves_existing_token_status(db_session, person):
    await repo.set_many(db_session, person.id, "mfcentral", {
        "bearer_token": "abc.def.ghi", "req_id": "123", "mobile": "+919999999999",
    })

    result = await mfcentral_save(
        MFCentralCredentials(pan="PANXYZ789K", security_answer="neshi"), person.id, db_session,
    )

    # Saving new PAN/security_answer shouldn't clobber an already-valid token.
    assert result.token_connected is True
