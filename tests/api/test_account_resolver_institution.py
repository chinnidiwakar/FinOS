"""Regression tests for bank-scoped account resolution."""

import uuid

import pytest

from api.models.holdings import Holding
from api.models.persons import Person
from api.services.account_resolver import resolve_account

pytestmark = pytest.mark.asyncio


async def test_same_last4_is_resolved_only_with_the_parsed_bank(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    idbi = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="IDBI", institution="IDBI Bank", currency="INR", is_asset=True,
        metadata_={"account_number": "1234567890123456"},
    )
    hdfc = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="HDFC", institution="HDFC Bank", currency="INR", is_asset=True,
        metadata_={"account_number": "9876543210123456"},
    )
    db_session.add_all([person, idbi, hdfc])
    await db_session.commit()

    assert await resolve_account(
        db_session, "3456", "savings", person_id=person.id, institution="idbi"
    ) == idbi.id
    assert await resolve_account(
        db_session, "3456", "savings", person_id=person.id, institution="hdfc"
    ) == hdfc.id
    assert await resolve_account(db_session, "3456", "savings", person_id=person.id) is None
