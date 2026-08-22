"""
Regression guard: POST /spend/confirm-all must clear needs_review.

Found during the 2026-07-08 deep audit — confirm_all copied category ->
user_category but never touched needs_review, so an LLM-unsure row (the
exact case Confirm All exists for) stayed in the Review queue forever
after being "confirmed", and the Review badge count never dropped.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio

from api.models.holdings import Holding
from api.models.persons import Person
from api.models.transactions import Transaction, TxnType
from api.routes.v1.spend import _NEEDS_REVIEW, confirm_all
from sqlalchemy import select


@pytest_asyncio.fixture
async def account(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    holding = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Test Savings", institution="Axis", currency="INR",
        is_asset=True, metadata_={"account_number": "123"},
    )
    db_session.add(holding)
    await db_session.commit()
    return person, holding


@pytest.mark.asyncio
async def test_confirm_all_clears_needs_review(db_session, account):
    person, holding = account
    txn = Transaction(
        id=uuid.uuid4(), account_id=holding.id, person_id=person.id,
        txn_date=date(2026, 4, 5), amount=Decimal("-100.00"),
        description_raw="x", txn_type=TxnType.standard,
        source="statement", source_row_hash=str(uuid.uuid4()),
        category="Food & Dining", needs_review=True,  # LLM was unsure
    )
    db_session.add(txn)
    await db_session.commit()

    result = await confirm_all(db_session, person.id, month="2026-04")
    assert result["confirmed"] == 1

    await db_session.refresh(txn)
    assert txn.user_category == "Food & Dining"
    assert txn.needs_review is False

    # Must no longer match the Review predicate used by both the badge count
    # and the review transaction list.
    still_in_review = (
        await db_session.execute(
            select(Transaction).where(Transaction.id == txn.id).where(_NEEDS_REVIEW)
        )
    ).scalar_one_or_none()
    assert still_in_review is None
