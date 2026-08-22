"""
account_resolver's "wallet" branch: Pluxee resolves by (last4, "wallet") like a
credit card; Amazon Pay Balance / Airtel Wallet carry no card number at all and
resolve by institution hint alone, same shape as Axis's no-last4 mandate debit.
"""

import uuid

import pytest
import pytest_asyncio

from api.models.holdings import Holding
from api.models.persons import Person
from api.services.account_resolver import resolve_account

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def person_with_wallets(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    pluxee = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="wallet",
        nickname="Pluxee Meal Card", institution="Pluxee", currency="INR",
        is_asset=True, metadata_={"last4": "1440"},
    )
    amazonpay = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="wallet",
        nickname="Amazon Pay Balance", institution="Amazon Pay", currency="INR",
        is_asset=True, metadata_={},
    )
    airtel = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="wallet",
        nickname="Airtel Wallet", institution="Airtel", currency="INR",
        is_asset=True, metadata_={},
    )
    for h in (pluxee, amazonpay, airtel):
        db_session.add(h)
    await db_session.commit()
    return person, pluxee, amazonpay, airtel


async def test_pluxee_resolves_by_last4(db_session, person_with_wallets):
    person, pluxee, _, _ = person_with_wallets
    account_id = await resolve_account(db_session, "1440", "wallet", person_id=person.id)
    assert account_id == pluxee.id


async def test_amazonpay_resolves_by_institution_when_last4_blank(db_session, person_with_wallets):
    person, _, amazonpay, _ = person_with_wallets
    account_id = await resolve_account(
        db_session, "", "wallet", person_id=person.id, institution="Amazon Pay",
    )
    assert account_id == amazonpay.id


async def test_airtel_resolves_by_institution_when_last4_blank(db_session, person_with_wallets):
    person, _, _, airtel = person_with_wallets
    account_id = await resolve_account(
        db_session, "", "wallet", person_id=person.id, institution="Airtel",
    )
    assert account_id == airtel.id


async def test_wallet_unknown_last4_returns_none(db_session, person_with_wallets):
    person, _, _, _ = person_with_wallets
    account_id = await resolve_account(db_session, "9999", "wallet", person_id=person.id)
    assert account_id is None


async def test_wallet_no_last4_no_institution_is_ambiguous(db_session, person_with_wallets):
    # Blank last4 with no institution hint would match all 3 wallet holdings —
    # refuse to guess, same "ambiguous" behavior as everywhere else in this module.
    person, _, _, _ = person_with_wallets
    account_id = await resolve_account(db_session, "", "wallet", person_id=person.id)
    assert account_id is None


async def test_wallet_does_not_leak_into_credit_card_lookup(db_session, person_with_wallets):
    person, pluxee, _, _ = person_with_wallets
    # Same last4 value, but a "cc" lookup must never match a wallet holding.
    account_id = await resolve_account(db_session, "1440", "cc", person_id=person.id)
    assert account_id is None
