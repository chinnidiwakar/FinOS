"""
Per-holding statement-password overrides.

Regression guard: set_override used to treat an omitted/None field as "clear",
so saving only a password silently deleted a previously-saved name-on-card
(the settings UI sends both fields, with null for the blank one). The result was
a "Saved." toast followed by a card that could no longer unlock its statement.
"""

import uuid

import pytest

from api.models.persons import Person
from api.repos import statement_secrets as repo


@pytest.mark.asyncio
async def test_setting_password_preserves_existing_name(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    await db_session.commit()

    holding_id = uuid.uuid4()
    await repo.set_override(db_session, person.id, holding_id, name_on_card="ROHAN VERMA")
    await db_session.commit()

    # Now save only a password — name_on_card omitted.
    await repo.set_override(db_session, person.id, holding_id, password="01011990")
    await db_session.commit()

    override = await repo.get_override(db_session, person.id, holding_id)
    assert override["name_on_card"] == "ROHAN VERMA"
    assert override["password"] == "01011990"


@pytest.mark.asyncio
async def test_setting_name_preserves_existing_password(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    await db_session.commit()

    holding_id = uuid.uuid4()
    await repo.set_override(db_session, person.id, holding_id, password="01011990")
    await repo.set_override(db_session, person.id, holding_id, name_on_card="ROHAN")
    await db_session.commit()

    override = await repo.get_override(db_session, person.id, holding_id)
    assert override["password"] == "01011990"
    assert override["name_on_card"] == "ROHAN"


@pytest.mark.asyncio
async def test_explicit_none_clears_only_that_field(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    await db_session.commit()

    holding_id = uuid.uuid4()
    await repo.set_override(
        db_session, person.id, holding_id, name_on_card="ROHAN", password="01011990"
    )
    await repo.set_override(db_session, person.id, holding_id, name_on_card=None)
    await db_session.commit()

    override = await repo.get_override(db_session, person.id, holding_id)
    assert "name_on_card" not in override
    assert override["password"] == "01011990"
