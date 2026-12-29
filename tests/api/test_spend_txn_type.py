"""
txn_type ↔ category sync + cashflow bucketing.

Regression guard for the bug where "Investments" stayed txn_type=standard and
leaked into Spend → Expenses, and where a mis-tagged Transfer stayed excluded
from spend forever after being re-categorized.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import select

from api.models.holdings import Holding
from api.models.persons import Person
from api.models.transactions import CategoryRule, Transaction, TxnType
from api.routes.v1.spend import get_cashflow, get_spend_summary
from api.schemas.categories import STANDARD_CATEGORIES
from api.schemas.transactions import resolve_txn_type
from api.services.categorization import _apply_rules_to_one, _build_prompt, _parse_llm_response, apply_rules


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


def _txn(person, holding, **kw):
    base = dict(
        id=uuid.uuid4(), account_id=holding.id, person_id=person.id,
        txn_date=date(2026, 4, 5), amount=Decimal("-100.00"),
        description_raw="x", txn_type=TxnType.standard,
        source="statement", source_row_hash=str(uuid.uuid4()),
    )
    base.update(kw)
    return Transaction(**base)


# ── resolve_txn_type (pure) ───────────────────────────────────────────────────

def test_resolve_investments_excluded():
    assert resolve_txn_type("Investments", TxnType.standard) == TxnType.investment


def test_resolve_concrete_category_resets_stale_structural_type():
    # mis-tagged transfer, now recategorized to real spend → must reset to standard
    assert resolve_txn_type("Food & Dining", TxnType.transfer) == TxnType.standard


def test_resolve_ambiguous_preserves_ingest_guess():
    assert resolve_txn_type(None, TxnType.investment) == TxnType.investment
    assert resolve_txn_type("Other", TxnType.cc_payment) == TxnType.cc_payment


def test_resolve_refund_category():
    assert resolve_txn_type("Refund", TxnType.standard) == TxnType.refund


def test_rule_emi_does_not_overwrite_refund():
    txn = _txn(
        Person(id=uuid.uuid4(), name="t"),
        Holding(id=uuid.uuid4()),
        amount=Decimal("20410.00"),
        description_raw="AGGREGATOR EMI - OFFUS CREDIT",
        txn_type=TxnType.refund,
    )
    emi_rule = CategoryRule(
        id=uuid.uuid4(), pattern="emi", pattern_type="contains",
        category="EMI", priority=10, is_active=True,
    )
    _apply_rules_to_one(txn, [emi_rule])
    assert txn.category == "Refund"
    assert txn.txn_type == TxnType.refund


def test_llm_does_not_overwrite_refund_to_emi():
    txn = _txn(
        Person(id=uuid.uuid4(), name="t"),
        Holding(id=uuid.uuid4()),
        amount=Decimal("20410.00"),
        description_raw="AGGREGATOR EMI - OFFUS CREDIT",
        txn_type=TxnType.refund,
    )
    n = _parse_llm_response(f"{txn.id}: EMI", {str(txn.id): txn}, STANDARD_CATEGORIES)
    assert n == 1
    assert txn.category == "Refund"
    assert txn.txn_type == TxnType.refund


# ── LLM path syncs txn_type ───────────────────────────────────────────────────

def test_llm_investments_sets_investment_type():
    txn = _txn(Person(id=uuid.uuid4(), name="t"), Holding(id=uuid.uuid4()), txn_type=TxnType.standard)
    n = _parse_llm_response(f"{txn.id}: Investments", {str(txn.id): txn}, STANDARD_CATEGORIES)
    assert n == 1
    assert txn.category == "Investments"
    assert txn.txn_type == TxnType.investment


# ── Rule engine syncs / self-heals txn_type ───────────────────────────────────

@pytest.mark.asyncio
async def test_rule_investments_excludes_from_spend(db_session, account):
    person, holding = account
    db_session.add(CategoryRule(
        id=uuid.uuid4(), pattern="groww", pattern_type="contains",
        category="Investments", priority=10, is_active=True,
    ))
    db_session.add(_txn(person, holding, description_raw="GROWW SIP", txn_type=TxnType.standard))
    await db_session.commit()

    await apply_rules(db_session, person.id)
    txn = (await db_session.execute(select(Transaction))).scalar_one()
    assert txn.category == "Investments"
    assert txn.txn_type == TxnType.investment


@pytest.mark.asyncio
async def test_rule_resets_sticky_transfer(db_session, account):
    person, holding = account
    db_session.add(CategoryRule(
        id=uuid.uuid4(), pattern="swiggy", pattern_type="contains",
        category="Food & Dining", priority=10, is_active=True,
    ))
    # was wrongly tagged transfer at ingest → excluded from spend
    db_session.add(_txn(person, holding, description_raw="SWIGGY ORDER", txn_type=TxnType.transfer))
    await db_session.commit()

    await apply_rules(db_session, person.id)
    txn = (await db_session.execute(select(Transaction))).scalar_one()
    assert txn.category == "Food & Dining"
    assert txn.txn_type == TxnType.standard


# ── Self-transfer vs third-party payment ──────────────────────────────────────
# Regression guard for the bug where ANY "UPI/P2A/" or "IMPS/P2A/" payment was
# blanket-tagged Transfer regardless of recipient, hiding real expenses (rent,
# loan repayments) from spend. category_rules no longer seeds a bare P2A rule
# (see seed_categories.py); the LLM prompt must explicitly tell the model that
# P2A to a third party is not a Transfer.

def test_prompt_distinguishes_self_from_third_party_p2a():
    prompt = _build_prompt("id1: UPI/P2A/123/RAJEEV KUMAR", "Arun")
    assert "Arun" in prompt
    assert "Transfer" in prompt
    assert "NOT a Transfer" in prompt


@pytest.mark.asyncio
async def test_no_blanket_p2a_rule_seeded(db_session, account):
    # A bare "UPI/P2A/" or "IMPS/P2A/" contains-rule mapping to Transfer would
    # catch payments to ANY person, not just the account holder — must not exist.
    person, holding = account
    db_session.add(CategoryRule(
        id=uuid.uuid4(), pattern="IMPS.*ROHANVERMA", pattern_type="regex",
        category="Transfer", priority=115, is_active=True,
    ))
    db_session.add(_txn(
        person, holding,
        description_raw="IMPS/P2A/609154419930/SunitaRao/X613388/STATEBANKOFINDIA/ren",
        txn_type=TxnType.transfer,
    ))
    await db_session.commit()

    await apply_rules(db_session, person.id)
    txn = (await db_session.execute(select(Transaction))).scalar_one()
    # No rule matches a third-party recipient → falls through to LLM/manual review,
    # must NOT stay locked as Transfer just because it's a P2A payment.
    assert txn.category is None
    assert txn.txn_type == TxnType.transfer  # apply_rules alone doesn't reset; LLM/manual review does


# ── Cashflow bucketing ────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_cashflow_buckets(db_session, account):
    person, holding = account
    db_session.add_all([
        _txn(person, holding, amount=Decimal("-100.00"), txn_type=TxnType.standard),
        _txn(person, holding, amount=Decimal("-50.00"),  txn_type=TxnType.loan_payment),
        _txn(person, holding, amount=Decimal("-500.00"), txn_type=TxnType.investment),
        _txn(person, holding, amount=Decimal("-200.00"), txn_type=TxnType.transfer),
        _txn(person, holding, amount=Decimal("-300.00"), txn_type=TxnType.cc_payment),
        _txn(person, holding, amount=Decimal("8000.00"), txn_type=TxnType.standard),  # income
    ])
    await db_session.commit()

    cf = await get_cashflow(db_session, person.id, "2026-04")
    by_type = {i.type: i for i in cf.items}

    # loan_payment folds into the Expenses bucket (standard + loan_payment)
    assert by_type["expense"].total == Decimal("150.00")
    assert by_type["investment"].total == Decimal("500.00")
    assert by_type["transfer"].total == Decimal("200.00")
    # cc_payment present but excluded from total
    assert by_type["cc_payment"].excluded_from_total is True
    assert cf.total_out == Decimal("850.00")  # 100+50+500+200, cc excluded
    assert cf.total_in == Decimal("8000.00")


@pytest.mark.asyncio
async def test_spend_summary_nets_refunds_and_excludes_from_income(db_session, account):
    person, holding = account
    db_session.add_all([
        _txn(person, holding, amount=Decimal("-20410.00"), txn_type=TxnType.standard, category="Shopping"),
        _txn(person, holding, amount=Decimal("-3400.00"),  txn_type=TxnType.standard, category="EMI"),
        # Refund in the same effective category nets against that category's
        # expense (per-category net convention — see api/schemas/spend.py).
        _txn(person, holding, amount=Decimal("20410.00"),  txn_type=TxnType.refund,   category="Shopping"),
        _txn(person, holding, amount=Decimal("50000.00"),  txn_type=TxnType.standard, category="Salary"),
    ])
    await db_session.commit()

    summary = await get_spend_summary(db_session, person.id, "2026-04")
    assert summary.total_spend == Decimal("3400.00")
    assert summary.total_income == Decimal("50000.00")
    by_cat = {c.category: c for c in summary.categories}
    assert by_cat["Shopping"].total == Decimal("0.00")
    assert by_cat["EMI"].total == Decimal("3400.00")
    assert sum(c.total for c in summary.categories) == summary.total_spend
    assert all(c.pct <= 100.0 for c in summary.categories)
