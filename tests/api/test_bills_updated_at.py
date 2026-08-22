"""
BillRead.updated_at — lets the UI show how fresh a bill's state is (last
touched by the bills job's materialize/reconcile pass, or a user action).
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio

from api.models.holdings import Holding
from api.models.persons import Person
from api.repos.bills import upsert_bill
from api.routes.v1.bills import list_bills

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def person_with_card(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    card = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="credit_card",
        nickname="Axis Neo", institution="Axis", currency="INR",
        is_asset=False, metadata_={"last4": "1234"},
    )
    db_session.add(card)
    await db_session.commit()
    return person, card


async def test_list_bills_includes_updated_at(db_session, person_with_card):
    person, card = person_with_card
    await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement", biller="Axis Neo",
        account_id=card.id, amount_due=Decimal("1000.00"), min_due=None,
        due_date=date.today(), statement_period=None, source="email", source_ref="msg1",
    )

    bills = await list_bills(person_id=person.id, db=db_session)

    assert len(bills) == 1
    assert bills[0].updated_at is not None
