"""
Savings account resolution: suffix vs. contains.

Regression guard: the savings branch used `account_number LIKE '%<last4>'`,
which is a *contains* match. An account whose number merely carried those
digits mid-string could be selected, booking a transaction to the wrong account
when only one such holding existed.
"""

import uuid

import pytest

from api.models.holdings import Holding
from api.models.persons import Person
from api.services.account_resolver import resolve_account

pytestmark = pytest.mark.asyncio


async def _person_with(db_session, *holdings):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    await db_session.flush()
    for h in holdings:
        h.person_id = person.id
        db_session.add(h)
    await db_session.commit()
    return person


def _savings(institution, account_number):
    return Holding(
        id=uuid.uuid4(), holding_type="savings_account", nickname=institution,
        institution=institution, currency="INR", is_asset=True,
        metadata_={"account_number": account_number},
    )


async def test_suffix_matches(db_session):
    h = _savings("HDFC Bank", "50100162116816")
    person = await _person_with(db_session, h)
    assert await resolve_account(db_session, "6816", "savings", person_id=person.id) == h.id


async def test_mid_string_digits_do_not_match(db_session):
    # "6816" appears mid-string but the number does NOT end with it.
    h = _savings("HDFC Bank", "681600004321")
    person = await _person_with(db_session, h)
    assert await resolve_account(db_session, "6816", "savings", person_id=person.id) is None


async def test_blank_last4_resolves_by_institution(db_session):
    hdfc = _savings("HDFC Bank", "50100162116816")
    axis = _savings("Axis Bank", "918020098765432")
    person = await _person_with(db_session, hdfc, axis)

    assert await resolve_account(
        db_session, "", "savings", person_id=person.id, institution="hdfc"
    ) == hdfc.id
    assert await resolve_account(
        db_session, "", "savings", person_id=person.id, institution="axis"
    ) == axis.id


async def test_blank_last4_without_institution_is_ambiguous(db_session):
    a = _savings("HDFC Bank", "50100162116816")
    b = _savings("Axis Bank", "918020098765432")
    person = await _person_with(db_session, a, b)
    assert await resolve_account(db_session, "", "savings", person_id=person.id) is None
