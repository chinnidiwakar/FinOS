"""
Insurance premium schedule date math.

Regression guard for the month-end drift: a monthly policy on the 31st has its
February occurrence clamped to the 28th, and advancing from that clamped date
used to anchor on 28 — permanently moving every later premium to the 28th.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from api.models.insurance import InsurancePolicy, PolicyPremium
from api.models.persons import Person
from api.services.insurance_premiums import (
    _maybe_advance_policy_next_due,
    advance_due_date,
)


def test_advance_monthly_clamps_short_month():
    assert advance_due_date(date(2026, 1, 31), "monthly") == date(2026, 2, 28)


def test_advance_with_anchor_recovers_month_end():
    feb = advance_due_date(date(2026, 1, 31), "monthly", anchor_day=31)
    assert feb == date(2026, 2, 28)
    assert advance_due_date(feb, "monthly", anchor_day=31) == date(2026, 3, 31)


def test_advance_leap_year():
    assert advance_due_date(date(2028, 1, 31), "monthly", anchor_day=31) == date(2028, 2, 29)


def test_advance_unknown_frequency_returns_none():
    assert advance_due_date(date(2026, 1, 1), "fortnightly") is None


@pytest.mark.asyncio
async def test_paid_february_premium_does_not_drift_to_28th(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    await db_session.flush()  # no ORM relationship → flush parent before the FK rows
    policy = InsurancePolicy(
        id=uuid.uuid4(), person_id=person.id, provider="HDFC Life",
        policy_name="Click 2 Protect", policy_category="life",
        policy_type="term", policy_owner="Self",
        premium_amount=Decimal("1000.00"), premium_frequency="monthly",
        next_premium_date=date(2026, 2, 28),
    )
    db_session.add(policy)
    # The generated schedule already contains the 31st (January), which is the
    # real anchor the fix should recover.
    db_session.add_all([
        PolicyPremium(
            id=uuid.uuid4(), policy_id=policy.id, due_date=date(2026, 1, 31),
            expected_amount=Decimal("1000.00"), payment_status="paid",
        ),
        PolicyPremium(
            id=uuid.uuid4(), policy_id=policy.id, due_date=date(2026, 2, 28),
            expected_amount=Decimal("1000.00"), payment_status="paid",
        ),
    ])
    await db_session.commit()

    feb_premium = (
        await db_session.execute(
            select(PolicyPremium).where(PolicyPremium.due_date == date(2026, 2, 28))
        )
    ).scalar_one()

    await _maybe_advance_policy_next_due(db_session, policy, feb_premium)
    await db_session.commit()

    # Must be 31 March, not 28 March.
    assert policy.next_premium_date == date(2026, 3, 31)
    assert policy.next_premium_date.day == 31
