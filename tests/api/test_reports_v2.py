"""Reports v2: overview, monthly comparison/trend, presets, snapshots."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from api.models.holdings import Holding, HoldingValuation
from api.models.persons import Person
from api.models.planning import MonthlySnapshot, ReportPreset
from api.models.transactions import Transaction, TxnType
from api.routes.v1.reports import (
    delete_report_preset,
    get_monthly_comparison,
    get_monthly_snapshots,
    get_monthly_trend,
    get_report_overview,
    list_report_presets,
    save_report_preset,
)
from api.schemas.reports import ReportPresetCreate

pytestmark = pytest.mark.asyncio


async def _setup(db_session):
    person = Person(id=uuid.uuid4(), name="Report User")
    db_session.add(person)
    sav = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Savings", institution="HDFC Bank", currency="INR",
        is_asset=True, metadata_={"account_number": "1234"},
    )
    db_session.add(sav)
    await db_session.commit()
    db_session.add(
        HoldingValuation(
            id=uuid.uuid4(), holding_id=sav.id, as_of_date=date.today(),
            value=Decimal("50000.00"), source="manual",
        )
    )
    await db_session.commit()
    return person, sav


def _txn(person, sav, d, amount, desc, category, txn_type=TxnType.standard):
    return Transaction(
        id=uuid.uuid4(), person_id=person.id, account_id=sav.id, txn_date=d,
        amount=Decimal(amount), txn_type=txn_type, description_raw=desc,
        merchant_clean=desc, category=category, source="manual",
        source_row_hash=uuid.uuid4().hex,
    )


async def test_overview_comparison_and_trend(db_session):
    person, sav = await _setup(db_session)
    today = date.today()
    this_month_start = today.replace(day=1)
    prev_month_start = (this_month_start - timedelta(days=1)).replace(day=1)
    db_session.add_all([
        _txn(person, sav, this_month_start, "100000.00", "Salary", "Salary"),
        _txn(person, sav, this_month_start, "-20000.00", "Swiggy", "Food & Dining"),
        _txn(person, sav, this_month_start, "-10000.00", "BigBasket", "Groceries"),
        _txn(person, sav, prev_month_start, "100000.00", "Salary", "Salary"),
        _txn(person, sav, prev_month_start, "-15000.00", "Swiggy", "Food & Dining"),
        _txn(person, sav, prev_month_start, "-5000.00", "BigBasket", "Groceries"),
        _txn(person, sav, this_month_start, "-99999.00", "Own Transfer", "Transfer", txn_type=TxnType.transfer),
    ])
    await db_session.commit()

    month_key = f"{today.year}-{today.month:02d}"
    comp = await get_monthly_comparison(db_session, person.id, month=month_key)
    assert comp.income == Decimal("100000.00")
    assert comp.expense == Decimal("30000.00")
    assert comp.net == Decimal("70000.00")
    assert comp.savings_rate == 70.0
    assert comp.previous_expense == Decimal("20000.00")
    cats = {c.category: c for c in comp.categories}
    assert cats["Food & Dining"].delta == Decimal("5000.00")
    assert cats["Food & Dining"].delta_pct == pytest.approx(33.3, abs=0.1)
    assert any(m.merchant == "Swiggy" for m in comp.top_merchants)

    month_end = (this_month_start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    overview = await get_report_overview(
        db_session, person.id, from_date=this_month_start, to_date=month_end
    )
    assert overview.income == Decimal("100000.00")
    assert overview.net == Decimal("70000.00")

    trend = await get_monthly_trend(db_session, person.id, months=3, end_month=month_key)
    assert [p.month for p in trend][-1] == month_key
    last = trend[-1]
    assert last.income == Decimal("100000.00")
    assert last.expense == Decimal("30000.00")
    assert last.savings_rate == 70.0


async def test_report_presets_crud(db_session):
    person, _ = await _setup(db_session)
    saved = await save_report_preset(
        ReportPresetCreate(name="My monthly view", report_type="cashflow", params={"month": "2026-12"}),
        db_session, person.id,
    )
    assert saved.name == "My monthly view"
    # Saving same name updates existing rather than duplicating
    updated = await save_report_preset(
        ReportPresetCreate(name="My monthly view", report_type="overview", params={"month": "2026-11"}),
        db_session, person.id,
    )
    assert updated.id == saved.id
    assert updated.report_type == "overview"
    presets = await list_report_presets(db_session, person.id)
    assert len(presets) == 1
    await delete_report_preset(saved.id, db_session, person.id)
    assert await list_report_presets(db_session, person.id) == []
    rows = (await db_session.execute(select(ReportPreset))).scalars().all()
    assert rows == []


async def test_monthly_snapshot_persists_and_refreshes(db_session):
    person, sav = await _setup(db_session)
    today = date.today()
    month_key = f"{today.year}-{today.month:02d}"
    db_session.add_all([
        _txn(person, sav, today, "80000.00", "Salary", "Salary"),
        _txn(person, sav, today, "-20000.00", "Rent", "Rent"),
    ])
    await db_session.commit()

    snaps = await get_monthly_snapshots(db_session, person.id, month=month_key, refresh=True, limit=12)
    assert len(snaps) == 1
    snap = snaps[0]
    assert snap.income == Decimal("80000.00")
    assert snap.expense == Decimal("20000.00")
    assert snap.net_worth == Decimal("50000.00")
    assert snap.savings_rate == 75.0
    assert snap.payload["previous_month"]
    stored = (await db_session.execute(select(MonthlySnapshot))).scalars().all()
    assert len(stored) == 1
    # Second refresh updates, does not duplicate
    await get_monthly_snapshots(db_session, person.id, month=month_key, refresh=True, limit=12)
    stored = (await db_session.execute(select(MonthlySnapshot))).scalars().all()
    assert len(stored) == 1
