"""`nature` tagging and derived counterparty balances.

Covers the whole point of the feature: money that isn't mine (a friend's card
spend + payback, a deposit I'm only holding, a pass-through) must never count as
my income or spend, and must leave *my* net worth flat while it moves gross
balances. Everything is derived from transactions.nature — no stored balance.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import select

from api.models.counterparties import Counterparty
from api.models.holdings import Holding, HoldingValuation
from api.models.persons import Person
from api.models.transactions import Transaction, TxnType
from api.routes.v1.dashboard import get_summary
from api.routes.v1.reconciliation import get_reconciliation_summary
from api.routes.v1.spend import get_spend_summary
from api.routes.v1.transactions import update_nature
from api.schemas.transactions import NatureUpdate
from api.services.counterparty import (
    per_counterparty_balances,
    total_balances,
)


@pytest_asyncio.fixture
async def account(db_session):
    person = Person(id=uuid.uuid4(), name="Me")
    holding = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="My Savings", institution="Axis", currency="INR",
        is_asset=True, metadata_={"account_number": "111"},
    )
    db_session.add_all([person, holding])
    await db_session.commit()
    return person, holding


def _bank(person, holding, *, amount, day=5, month=4, desc="x", **kw):
    base = dict(
        id=uuid.uuid4(), account_id=holding.id, person_id=person.id,
        txn_date=date(2026, month, day), amount=Decimal(amount),
        description_raw=desc, txn_type=TxnType.standard, source="statement",
        source_row_hash=str(uuid.uuid4()),
    )
    base.update(kw)
    return Transaction(**base)


# ── Pure balance math (no HTTP) ──────────────────────────────────────────────

@pytest.mark.asyncio
async def test_reimbursement_nets_to_zero_and_never_touches_income_spend(db_session, account):
    person, holding = account
    db_session.add_all([
        # friend's card purchase: -2000, he owes me 2000
        _bank(person, holding, amount="-2000", desc="FRIEND CARD", nature="reimbursement"),
        # he pays me back: +2000, owed 0
        _bank(person, holding, amount="2000", day=9, desc="FRIEND PAYBACK", nature="reimbursement"),
        # a genuine expense so totals are non-zero and prove the filter works
        _bank(person, holding, amount="-300", desc="SWIGGY", user_category="Food & Dining"),
    ])
    await db_session.commit()

    summary = await get_spend_summary(db_session, person.id, "2026-04")
    assert summary.total_spend == Decimal("300")
    assert summary.total_income == Decimal("0")
    # nature rows are not in either category breakdown
    assert {c.category for c in summary.categories} == {"Food & Dining"}
    assert summary.income_categories == []

    receivable, payable = await total_balances(db_session, person.id)
    assert receivable == Decimal("0")   # purchase +2000 owed, payback -2000
    assert payable == Decimal("0")

    balances = await per_counterparty_balances(db_session, person.id)
    # no counterparty was named, so nothing surfaces in the per-person list
    assert balances == []


@pytest.mark.asyncio
async def test_custody_deposit_is_held_until_returned(db_session, account):
    person, holding = account
    cp = Counterparty(id=uuid.uuid4(), person_id=person.id, name="Sister")
    db_session.add(cp)
    await db_session.commit()

    deposit = _bank(person, holding, amount="40000", desc="SISTER DEPOSIT",
                    nature="custody", counterparty_id=cp.id)
    db_session.add(deposit)
    await db_session.commit()

    receivable, payable = await total_balances(db_session, person.id)
    assert payable == Decimal("40000")
    assert receivable == Decimal("0")

    # Not income
    summary = await get_spend_summary(db_session, person.id, "2026-04")
    assert summary.total_income == Decimal("0")
    assert summary.total_spend == Decimal("0")

    rows = await per_counterparty_balances(db_session, person.id)
    assert len(rows) == 1
    assert rows[0]["name"] == "Sister"
    assert rows[0]["held_by_you"] == Decimal("40000")
    assert rows[0]["owed_to_you"] == Decimal("0")

    # she takes it back — held balance returns to zero
    db_session.add(_bank(person, holding, amount="-40000", day=20, desc="SISTER RETURN",
                         nature="custody", counterparty_id=cp.id))
    await db_session.commit()
    rows = await per_counterparty_balances(db_session, person.id)
    assert rows[0]["held_by_you"] == Decimal("0")


@pytest.mark.asyncio
async def test_pass_through_nets_zero(db_session, account):
    person, holding = account
    db_session.add_all([
        _bank(person, holding, amount="15000", desc="COLLEAGUE IN", nature="pass_through"),
        _bank(person, holding, amount="-15000", day=12, desc="TO FAMILY", nature="pass_through"),
    ])
    await db_session.commit()

    receivable, payable = await total_balances(db_session, person.id)
    assert receivable == Decimal("0")
    assert payable == Decimal("0")

    summary = await get_spend_summary(db_session, person.id, "2026-04")
    assert summary.total_spend == Decimal("0")
    assert summary.total_income == Decimal("0")


@pytest.mark.asyncio
async def test_lending_is_receivable(db_session, account):
    person, holding = account
    db_session.add(_bank(person, holding, amount="-5000", desc="LENT TO RAHUL", nature="lending"))
    await db_session.commit()
    receivable, payable = await total_balances(db_session, person.id)
    assert receivable == Decimal("5000")
    assert payable == Decimal("0")


# ── Adjusted net worth ──────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_custody_deposit_does_not_change_own_net_worth(db_session, account):
    person, holding = account
    # 100k sitting in the savings account
    db_session.add(HoldingValuation(
        id=uuid.uuid4(), holding_id=holding.id, as_of_date=date(2026, 4, 1),
        value=Decimal("100000"), source="statement",
    ))
    db_session.add(_bank(person, holding, amount="40000", desc="SISTER DEPOSIT", nature="custody"))
    # reflect the deposit in the account balance too (as ingest would)
    db_session.add(HoldingValuation(
        id=uuid.uuid4(), holding_id=holding.id, as_of_date=date(2026, 4, 6),
        value=Decimal("140000"), source="statement",
    ))
    await db_session.commit()

    summary = await get_summary(db_session, person.id)
    # gross went up by the deposit, own net worth did not
    assert summary.net_worth == Decimal("140000")
    assert summary.net_worth_gross == Decimal("140000")
    assert summary.net_worth_own == Decimal("100000")
    assert summary.counterparty_payable == Decimal("40000")
    assert summary.counterparty_receivable == Decimal("0")

    # returning it leaves own net worth flat again
    db_session.add(_bank(person, holding, amount="-40000", day=10, desc="SISTER RETURN", nature="custody"))
    db_session.add(HoldingValuation(
        id=uuid.uuid4(), holding_id=holding.id, as_of_date=date(2026, 4, 11),
        value=Decimal("100000"), source="statement",
    ))
    await db_session.commit()
    summary = await get_summary(db_session, person.id)
    assert summary.net_worth_own == Decimal("100000")
    assert summary.counterparty_payable == Decimal("0")


# ── Reconciliation bridge ──────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_counterparty_net_enters_reconciliation_bridge(db_session, account):
    person, holding = account
    db_session.add_all([
        _bank(person, holding, amount="-100", desc="LUNCH", user_category="Food & Dining"),
        _bank(person, holding, amount="5000", desc="HELD", nature="custody"),
    ])
    await db_session.commit()

    recc = await get_reconciliation_summary(
        db_session, person.id, from_=date(2026, 4, 1), to=date(2026, 4, 30)
    )
    assert recc.income == Decimal("0")
    assert recc.spend == Decimal("100")
    assert recc.counterparty_net == Decimal("5000")
    # savings are negative, but the custodial inflow is expected cash movement too
    assert recc.expected_delta_cash == Decimal("-100") + Decimal("5000")


# ── HTTP endpoint: nature tagging ─────────────────────────────────────────

@pytest.mark.asyncio
async def test_update_nature_sets_fields_creates_counterparty_and_clears(db_session, account):
    person, holding = account
    txn = _bank(person, holding, amount="-2000", desc="FRIEND CARD", txn_type=TxnType.cc_payment)
    db_session.add(txn)
    await db_session.commit()

    out = await update_nature(
        txn.id,
        NatureUpdate(nature="reimbursement", counterparty_name="Rahul"),
        db_session,
        person.id,
    )
    assert out.nature == "reimbursement"
    assert out.counterparty_id is not None
    # a counterparty row was created for that name
    cp = (await db_session.execute(
        select(Counterparty).where(Counterparty.id == out.counterparty_id)
    )).scalar_one()
    assert cp.name == "Rahul"
    # forced off any structural type so analytics can't pick it up
    assert out.txn_type == TxnType.standard
    assert out.user_category == "Reimbursement"

    # clearing removes the nature, the link, and the auto-applied label
    cleared = await update_nature(txn.id, NatureUpdate(nature=None), db_session, person.id)
    assert cleared.nature is None
    assert cleared.counterparty_id is None
    assert cleared.user_category is None


@pytest.mark.asyncio
async def test_update_nature_rejects_invalid_value(db_session, account):
    person, holding = account
    txn = _bank(person, holding, amount="-2000")
    db_session.add(txn)
    await db_session.commit()
    with pytest.raises(Exception):
        await update_nature(txn.id, NatureUpdate(nature="bogus"), db_session, person.id)


@pytest.mark.asyncio
async def test_update_nature_unknown_counterparty_id_404(db_session, account):
    person, holding = account
    txn = _bank(person, holding, amount="-2000")
    db_session.add(txn)
    await db_session.commit()
    with pytest.raises(Exception):
        await update_nature(
            txn.id,
            NatureUpdate(nature="lending", counterparty_id=uuid.uuid4()),
            db_session,
            person.id,
        )


# ── Categorization must not clobber nature rows ───────────────────────────

@pytest.mark.asyncio
async def test_categorization_skips_nature_rows(db_session, account):
    from api.services.categorization import apply_rules

    person, holding = account
    from api.models.transactions import CategoryRule
    db_session.add(CategoryRule(
        id=uuid.uuid4(), pattern="swiggy", pattern_type="contains",
        category="Food & Dining", priority=10, is_active=True,
    ))
    db_session.add(_bank(person, holding, amount="-200", desc="SWIGGY ORDER", nature="reimbursement"))
    await db_session.commit()

    await apply_rules(db_session, person.id)
    txn = (await db_session.execute(select(Transaction))).scalar_one()
    # automation left the manually-tagged row alone
    assert txn.category is None
    assert txn.nature == "reimbursement"


# ── Historical net-worth chart adjusts every point ────────────────────────

@pytest.mark.asyncio
async def test_net_worth_history_excludes_held_money_on_each_day(db_session, account):
    from api.routes.v1.investments import get_net_worth_history

    person, holding = account
    db_session.add_all([
        HoldingValuation(id=uuid.uuid4(), holding_id=holding.id, as_of_date=date(2026, 4, 1),
                         value=Decimal("100000"), source="statement"),
        HoldingValuation(id=uuid.uuid4(), holding_id=holding.id, as_of_date=date(2026, 4, 6),
                         value=Decimal("140000"), source="statement"),
        HoldingValuation(id=uuid.uuid4(), holding_id=holding.id, as_of_date=date(2026, 4, 11),
                         value=Decimal("100000"), source="statement"),
        _bank(person, holding, amount="40000", day=5, desc="HELD", nature="custody"),
        _bank(person, holding, amount="-40000", day=10, desc="RETURNED", nature="custody"),
    ])
    await db_session.commit()

    history = await get_net_worth_history(db_session, person.id)
    by_date = {p.date: p for p in history}
    assert set(by_date) == {"2026-04-01", "2026-04-06", "2026-04-11"}
    # gross bulges while she holds the money; own net worth stays flat
    assert by_date["2026-04-06"].net_worth == 140000
    assert by_date["2026-04-06"].net_worth_own == 100000
    assert by_date["2026-04-01"].net_worth_own == 100000
    assert by_date["2026-04-11"].net_worth_own == 100000


# ── Counterparties CRUD endpoints ─────────────────────────────────────────

@pytest.mark.asyncio
async def test_counterparty_crud(db_session, account):
    from api.routes.v1.counterparties import (
        create_counterparty, delete_counterparty, list_counterparties, update_counterparty,
    )
    from api.schemas.counterparties import CounterpartyCreate, CounterpartyUpdate

    person, _ = account
    created = await create_counterparty(CounterpartyCreate(name="Rahul", relationship="friend"), db_session, person.id)
    assert created.name == "Rahul"

    listed = await list_counterparties(db_session, person.id)
    assert [c.name for c in listed] == ["Rahul"]

    renamed = await update_counterparty(created.id, CounterpartyUpdate(name="Rahul K"), db_session, person.id)
    assert renamed.name == "Rahul K"

    await delete_counterparty(created.id, db_session, person.id)
    assert await list_counterparties(db_session, person.id) == []


@pytest.mark.asyncio
async def test_counterparty_duplicate_name_rejected(db_session, account):
    from api.routes.v1.counterparties import create_counterparty
    from api.schemas.counterparties import CounterpartyCreate

    person, _ = account
    await create_counterparty(CounterpartyCreate(name="Rahul"), db_session, person.id)
    with pytest.raises(Exception):
        await create_counterparty(CounterpartyCreate(name="rahul"), db_session, person.id)


@pytest.mark.asyncio
async def test_counterparty_rename_onto_existing_name_is_409_not_500(db_session, account):
    from fastapi import HTTPException

    from api.routes.v1.counterparties import create_counterparty, update_counterparty
    from api.schemas.counterparties import CounterpartyCreate, CounterpartyUpdate

    person, _ = account
    await create_counterparty(CounterpartyCreate(name="Rahul"), db_session, person.id)
    other = await create_counterparty(CounterpartyCreate(name="Sister"), db_session, person.id)
    await db_session.commit()

    with pytest.raises(HTTPException) as exc:
        await update_counterparty(other.id, CounterpartyUpdate(name="rahul"), db_session, person.id)
    assert exc.value.status_code == 409


@pytest.mark.asyncio
async def test_assigning_real_category_clears_nature(db_session, account):
    from api.routes.v1.transactions import update_category
    from api.schemas.transactions import CategoryUpdate

    person, holding = account
    txn = _bank(person, holding, amount="-2000", nature="reimbursement")
    db_session.add(txn)
    await db_session.commit()

    out = await update_category(txn.id, CategoryUpdate(user_category="Food & Dining"), db_session, person.id)
    assert out.nature is None
    assert out.counterparty_id is None
    assert out.txn_type == TxnType.standard


# ── New income categories are standard (count as income), not structural ──

def test_income_categories_are_standard():
    from api.schemas.categories import STANDARD_CATEGORIES
    from api.schemas.transactions import resolve_txn_type
    from api.models.transactions import TxnType

    for cat in ("Rent Received", "Honorarium / Consulting", "Business / Side Income", "Interest Income"):
        assert cat in STANDARD_CATEGORIES
        assert resolve_txn_type(cat, TxnType.standard) == TxnType.standard

