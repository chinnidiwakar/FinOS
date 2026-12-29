"""
Net-per-category/day refund math.

Pure helper cases run without a DB. The DB-backed cases at the bottom verify
spend summary, daily, budgets, dashboard, cashflow and breakdown agree on the
same convention (see api/schemas/spend.py).
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest_asyncio

from api.models.holdings import Holding
from api.models.persons import Person
from api.models.planning import Budget
from api.models.transactions import Transaction, TxnType
from api.routes.v1.budgets import list_budgets
from api.routes.v1.dashboard import get_summary
from api.routes.v1.spend import get_breakdown, get_cashflow, get_spend_summary
from api.schemas.spend import (
    category_net_total,
    category_pct,
    net_category_totals,
    net_daily_spend_by_category,
    total_spend_from_raw_nets,
)


# ── pure helpers ──────────────────────────────────────────────────────────────

def test_category_net_partial_refund_and_clamps():
    assert category_net_total(Decimal("-1000"), Decimal("400")) == Decimal("600")
    # refund > expense in that category (no-purchase refund) clamps to zero
    assert category_net_total(Decimal("0"), Decimal("500")) == Decimal("0")
    assert category_net_total(Decimal("-100"), Decimal("500")) == Decimal("0")
    # negative refund reversal stays in the expense sum
    assert category_net_total(Decimal("-1200"), Decimal("0")) == Decimal("1200")


def test_net_category_totals_different_category_refund_does_not_offset():
    totals = net_category_totals(
        {"Shopping": Decimal("-1000"), "EMI": Decimal("-200")},
        {"Shopping": Decimal("400"), "Refund": Decimal("500")},
    )
    assert totals["Shopping"] == Decimal("600")
    assert totals["EMI"] == Decimal("200")
    assert totals["Refund"] == Decimal("0")
    assert sum(totals.values()) == Decimal("800")

    raw = [Decimal("-1000") + Decimal("400"), Decimal("-200"), Decimal("500")]
    assert total_spend_from_raw_nets(raw) == Decimal("800")


def test_pct_never_exceeds_100_when_totals_reconcile():
    totals = net_category_totals(
        {"Shopping": Decimal("-600"), "EMI": Decimal("0")},
        {"EMI": Decimal("200")},
    )
    total = sum(totals.values())
    pcts = {k: category_pct(v, total) for k, v in totals.items()}
    assert all(p <= 100.0 for p in pcts.values())
    assert round(sum(pcts.values()), 6) == 100.0
    assert category_pct(Decimal("10"), Decimal("0")) == 0.0


def test_daily_net_by_category_clamps_and_groups_refunds_to_own_category():
    d1 = date(2026, 4, 5)
    d2 = date(2026, 4, 6)
    expense = {
        (d1, "Shopping"): Decimal("-1000"),
        (d1, "EMI"): Decimal("-200"),
    }
    refunds = {
        (d1, "Refund"): Decimal("500"),   # separate category, must not offset Shopping
        (d2, "Shopping"): Decimal("100"),  # refund on a day with no Shopping expense
    }
    rows = net_daily_spend_by_category(expense, refunds)
    assert rows == [(d1, Decimal("1200")), (d2, Decimal("0"))]


# ── DB-backed behaviour ───────────────────────────────────────────────────────

@pytest_asyncio.fixture
async def account(db_session):
    person = Person(id=uuid.uuid4(), name="Refund Tester")
    db_session.add(person)
    holding = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Test Savings", institution="Axis", currency="INR",
        is_asset=True, metadata_={"account_number": "123"},
    )
    db_session.add(holding)
    await db_session.commit()
    return person, holding


def _txn(person, holding, **kw):
    base = dict(
        id=uuid.uuid4(), account_id=holding.id, person_id=person.id,
        txn_date=date(2026, 4, 5), amount=Decimal("-100.00"),
        description_raw="x", txn_type=TxnType.standard,
        source="statement", source_row_hash=str(uuid.uuid4()),
    )
    base.update(kw)
    return Transaction(**base)


async def test_refund_same_category_partial_and_summary_reconciles(db_session, account):
    person, holding = account
    db_session.add_all([
        _txn(person, holding, amount=Decimal("-1000"), category="Shopping"),
        _txn(person, holding, amount=Decimal("-200"), category="EMI"),
        _txn(
            person, holding, amount=Decimal("400"), txn_type=TxnType.refund,
            category="Shopping", txn_date=date(2026, 4, 5),
        ),
    ])
    await db_session.commit()

    summary = await get_spend_summary(db_session, person.id, "2026-04")
    by_cat = {c.category: c for c in summary.categories}
    assert by_cat["Shopping"].total == Decimal("600")
    assert by_cat["EMI"].total == Decimal("200")
    assert summary.total_spend == Decimal("800")
    assert sum(c.total for c in summary.categories) == summary.total_spend
    assert all(c.pct <= 100.0 for c in summary.categories)
    # same-day refunds net per category/day
    assert sum(d.total for d in summary.daily_spend) == summary.total_spend


async def test_refund_different_category_clamps_and_reconciles(db_session, account):
    person, holding = account
    db_session.add_all([
        _txn(person, holding, amount=Decimal("-1000"), category="Shopping"),
        _txn(person, holding, amount=Decimal("-200"), category="EMI"),
        _txn(
            person, holding, amount=Decimal("500"), txn_type=TxnType.refund,
            category="Refund", txn_date=date(2026, 4, 5),
        ),
    ])
    await db_session.commit()

    summary = await get_spend_summary(db_session, person.id, "2026-04")
    by_cat = {c.category: c for c in summary.categories}
    assert by_cat["Shopping"].total == Decimal("1000")
    assert by_cat["EMI"].total == Decimal("200")
    assert by_cat["Refund"].total == Decimal("0")
    assert summary.total_spend == Decimal("1200")
    assert sum(c.total for c in summary.categories) == summary.total_spend
    assert all(c.pct <= 100.0 for c in summary.categories)
    assert sum(d.total for d in summary.daily_spend) == summary.total_spend


async def test_refund_across_days_daily_clamps_at_zero(db_session, account):
    person, holding = account
    db_session.add_all([
        _txn(person, holding, amount=Decimal("-1000"), category="Shopping", txn_date=date(2026, 4, 1)),
        _txn(
            person, holding, amount=Decimal("400"), txn_type=TxnType.refund,
            category="Shopping", txn_date=date(2026, 4, 5),
        ),
    ])
    await db_session.commit()

    summary = await get_spend_summary(db_session, person.id, "2026-04")
    by_cat = {c.category: c for c in summary.categories}
    assert by_cat["Shopping"].total == Decimal("600")
    assert summary.total_spend == Decimal("600")
    daily = {d.day: d.total for d in summary.daily_spend}
    assert daily[date(2026, 4, 1)] == Decimal("1000")
    # refund-only day is clamped at 0 (documented)
    assert daily[date(2026, 4, 5)] == Decimal("0")


async def test_no_purchase_refund_yields_zero_spend(db_session, account):
    person, holding = account
    db_session.add(
        _txn(
            person, holding, amount=Decimal("500"), txn_type=TxnType.refund,
            category="Refund", txn_date=date(2026, 4, 10),
        )
    )
    await db_session.commit()

    summary = await get_spend_summary(db_session, person.id, "2026-04")
    assert summary.total_spend == Decimal("0")
    assert all(c.total == Decimal("0") for c in summary.categories)
    assert all(c.pct == 0.0 for c in summary.categories)
    assert all(d.total == Decimal("0") for d in summary.daily_spend)


async def test_negative_refund_reversal_counts_as_spend(db_session, account):
    person, holding = account
    db_session.add_all([
        _txn(person, holding, amount=Decimal("-1000"), category="Shopping"),
        # refund reversal (txn_type=refund, amount<0) stays in negative expenses
        _txn(person, holding, amount=Decimal("-200"), txn_type=TxnType.refund, category="Refund"),
    ])
    await db_session.commit()

    summary = await get_spend_summary(db_session, person.id, "2026-04")
    by_cat = {c.category: c for c in summary.categories}
    assert by_cat["Shopping"].total == Decimal("1000")
    assert by_cat["Refund"].total == Decimal("200")
    assert summary.total_spend == Decimal("1200")


async def test_budget_spent_matches_net_category_spend(db_session, account):
    person, holding = account
    db_session.add(Budget(
        id=uuid.uuid4(), person_id=person.id, category="Shopping",
        monthly_limit=Decimal("1000"), alert_threshold_pct=80,
    ))
    db_session.add_all([
        _txn(person, holding, amount=Decimal("-1000"), category="Shopping"),
        _txn(person, holding, amount=Decimal("400"), txn_type=TxnType.refund, category="Shopping"),
    ])
    await db_session.commit()

    budgets = await list_budgets(db_session, person.id, "2026-04")
    shopping = next(b for b in budgets if b.category == "Shopping")
    summary = await get_spend_summary(db_session, person.id, "2026-04")
    by_cat = {c.category: c.total for c in summary.categories}
    assert shopping.spent == Decimal("600")
    assert shopping.spent == by_cat["Shopping"]
    assert shopping.remaining == Decimal("400")
    assert shopping.pct_used == 60.0


async def test_dashboard_cashflow_and_breakdown_match_spend_summary(db_session, account):
    person, holding = account
    db_session.add_all([
        _txn(person, holding, amount=Decimal("-1000"), category="Shopping", subcategory="Online"),
        _txn(person, holding, amount=Decimal("-200"), category="EMI"),
        _txn(
            person, holding, amount=Decimal("400"), txn_type=TxnType.refund,
            category="Shopping", subcategory="Online",
        ),
        _txn(person, holding, amount=Decimal("50000"), category="Salary"),
    ])
    await db_session.commit()

    summary = await get_spend_summary(db_session, person.id, "2026-04")
    assert summary.total_spend == Decimal("800")

    dash = await get_summary(db_session, person.id)
    april = next(m for m in dash.monthly_spend if m.month == "2026-04")
    assert april.total == summary.total_spend

    cf = await get_cashflow(db_session, person.id, "2026-04")
    expense_bucket = next(i for i in cf.items if i.type == "expense")
    assert expense_bucket.total == summary.total_spend

    breakdown = await get_breakdown(
        db_session, person.id, "2026-04", group_by="subcategory",
        category="Shopping", limit=10,
    )
    assert sum(r.total for r in breakdown) == Decimal("600")
