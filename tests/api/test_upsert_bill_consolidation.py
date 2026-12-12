"""
Cross-source bill consolidation in upsert_bill.

The same utility bill often arrives from more than one source (a DISCOM's own
alert, an aggregator like OneCard, Amazon Pay) and each names the biller
differently. The `••<account-ref>` suffix is the bill's identity — the same
join key settle_bill_by_account matches on — so a same-kind, same-due-date bill
carrying that suffix must be refreshed in place, not inserted as a second row.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from api.models.persons import Person
from api.repos.bills import upsert_bill


@pytest.fixture
async def person(db_session):
    p = Person(id=uuid.uuid4(), name="Test")
    db_session.add(p)
    await db_session.commit()
    return p


@pytest.mark.asyncio
async def test_two_sources_one_bill(db_session, person):
    """The aggregator names it one way, the DISCOM another — one row wins."""
    first = await upsert_bill(
        db_session, person_id=person.id, kind="utility",
        biller="Southern Power Distribution Company of Telangana Limited ••100336972",
        due_date=date(2026, 12, 15), amount_due=Decimal("240.00"),
        source="email", source_ref="alert@getonecard.app:100336972", category="electricity",
    )
    second = await upsert_bill(
        db_session, person_id=person.id, kind="utility",
        biller="TSSPDCL ••100336972",
        due_date=date(2026, 12, 15), amount_due=Decimal("240.00"),
        source="sms", source_ref="notification:100336972", category="electricity",
    )
    assert second.id == first.id
    # The refreshed row carries the latest source's provenance.
    assert second.source_ref == "notification:100336972"


@pytest.mark.asyncio
async def test_different_refs_same_due_date_stay_separate(db_session, person):
    a = await upsert_bill(
        db_session, person_id=person.id, kind="utility",
        biller="APEPDCL ••112419M025096668", due_date=date(2026, 12, 23),
        amount_due=Decimal("267.00"), category="electricity",
    )
    b = await upsert_bill(
        db_session, person_id=person.id, kind="utility",
        biller="APEPDCL ••112419M025370593", due_date=date(2026, 12, 23),
        amount_due=Decimal("78.00"), category="electricity",
    )
    assert a.id != b.id


@pytest.mark.asyncio
async def test_exact_biller_key_still_wins(db_session, person):
    """The original (person, kind, biller, due_date) dedupe is unchanged."""
    first = await upsert_bill(
        db_session, person_id=person.id, kind="utility",
        biller="APEPDCL ••112419M025096668", due_date=date(2026, 12, 23),
        amount_due=Decimal("267.00"), category="electricity",
    )
    again = await upsert_bill(
        db_session, person_id=person.id, kind="utility",
        biller="APEPDCL ••112419M025096668", due_date=date(2026, 12, 23),
        amount_due=Decimal("275.00"), category="electricity",
    )
    assert again.id == first.id
    assert again.amount_due == Decimal("275.00")


@pytest.mark.asyncio
async def test_consolidation_never_touches_paid_bills(db_session, person):
    """A paid bill must not be silently refreshed by another source — the
    status is respected, same as the exact-key path."""
    from api.models.bills import Bill
    from sqlalchemy import select

    paid = await upsert_bill(
        db_session, person_id=person.id, kind="utility",
        biller="TSSPDCL ••100336972", due_date=date(2026, 12, 15),
        amount_due=Decimal("240.00"), category="electricity",
    )
    paid.status = "paid"
    await db_session.commit()

    await upsert_bill(
        db_session, person_id=person.id, kind="utility",
        biller="Southern Power Distribution Company of Telangana Limited ••100336972",
        due_date=date(2026, 12, 15), amount_due=Decimal("250.00"),
        source="email", source_ref="alert@getonecard.app:100336972", category="electricity",
    )

    row = (await db_session.execute(select(Bill).where(Bill.id == paid.id))).scalar_one()
    assert row.status == "paid"
    assert row.biller == "TSSPDCL ••100336972"
    assert row.amount_due == Decimal("240.00")


@pytest.mark.asyncio
async def test_consolidation_scoped_to_utility_kind(db_session, person):
    """cc_statement/subscription billers keep their exact-key semantics."""
    from api.models.bills import Bill
    from sqlalchemy import func, select

    a = await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement",
        biller="Axis Bank ••5172", due_date=date(2026, 12, 4),
        amount_due=Decimal("1108.00"), category="credit_card",
    )
    b = await upsert_bill(
        db_session, person_id=person.id, kind="cc_statement",
        biller="Axis Card ••5172", due_date=date(2026, 12, 4),
        amount_due=Decimal("1108.00"), category="credit_card",
    )
    assert a.id != b.id

    count = (await db_session.execute(
        select(func.count()).select_from(Bill).where(Bill.person_id == person.id)
    )).scalar_one()
    assert count == 2
