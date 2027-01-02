"""
Recurring-series persistence + sync pipeline tests (api/services/recurring_sync.py
+ api/repos/recurring.py). Service-layer, mirroring test_bills.py.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import select

from api.models.holdings import Holding
from api.models.persons import Person
from api.models.recurring import CANDIDATE, REJECTED, RecurringSeries
from api.models.transactions import Transaction, TxnType
from api.repos.recurring import list_series, set_status, upsert_series
from api.services.recurring_sync import sync_recurring_series

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def person_with_account(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    acct = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Axis Sav", institution="Axis", currency="INR",
        is_asset=True, metadata_={"account_number": "999"},
    )
    db_session.add(acct)
    await db_session.commit()
    return person, acct


def _txn(person, holding, **kw):
    base = dict(
        id=uuid.uuid4(), account_id=holding.id, person_id=person.id,
        txn_date=date.today(), amount=Decimal("-500.00"),
        description_raw="x", txn_type=TxnType.standard,
        source="statement", source_row_hash=str(uuid.uuid4()),
    )
    base.update(kw)
    return Transaction(**base)


# ── Detection → persistence ───────────────────────────────────────────────────

async def test_sync_persists_high_confidence_monthly(db_session, person_with_account):
    person, acct = person_with_account
    for i in range(3):
        db_session.add(_txn(
            person, acct, amount=Decimal("-499.00"),
            txn_date=date.today() - timedelta(days=31 * i),
            description_raw="UPI-NETFLIX-netflix@hdfcbank-AUTOPAY",
        ))
    await db_session.commit()

    stats = await sync_recurring_series(db_session, person.id, use_llm=False)
    assert stats["high"] >= 1

    series = await list_series(db_session, person.id, statuses=["active"])
    assert any("Netflix" in s.merchant_label for s in series)
    netflix = next(s for s in series if "Netflix" in s.merchant_label)
    assert netflix.cadence == "monthly"
    assert netflix.confidence == "high"


async def test_ach_mandate_surfaced_despite_investment_type(db_session, person_with_account):
    # SIP debits are txn_type=investment (excluded from spend) but must still be
    # detected as a high-confidence recurring mandate.
    person, acct = person_with_account
    for i in range(3):
        db_session.add(_txn(
            person, acct, amount=Decimal("-10000.00"), txn_type=TxnType.investment,
            txn_date=date.today() - timedelta(days=30 * i),
            description_raw=f"ACH-DR-Groww-0000ABC{i}DEF252431026644-UTIB7",
        ))
    await db_session.commit()

    await sync_recurring_series(db_session, person.id, use_llm=False)
    series = await list_series(db_session, person.id, statuses=["active"])
    groww = next((s for s in series if s.merchant_label == "Groww"), None)
    assert groww is not None
    assert groww.kind == "MANDATE"
    assert groww.confidence == "high"


async def test_uncertain_tier_becomes_candidate(db_session, person_with_account):
    # Monthly cadence but wildly varying amount → uncertain → review queue
    # (no LLM, so it stays a candidate).
    person, acct = person_with_account
    amounts = ["-1200.00", "-5400.00", "-800.00"]
    for i, amt in enumerate(amounts):
        db_session.add(_txn(
            person, acct, amount=Decimal(amt),
            txn_date=date.today() - timedelta(days=30 * i),
            description_raw="UPI-SOME VARIABLE BILLER-vbpay@ybl-YESB-PAID",
        ))
    await db_session.commit()

    stats = await sync_recurring_series(db_session, person.id, use_llm=False)
    assert stats["uncertain"] >= 1
    candidates = await list_series(db_session, person.id, statuses=[CANDIDATE])
    assert len(candidates) >= 1


async def test_email_rows_grouped_by_merchant_clean(db_session, person_with_account):
    # Three email-sourced debits whose description_raw is the full body (date
    # prefix) but share merchant_clean — must group into ONE series.
    person, acct = person_with_account
    for i in range(3):
        d = date.today() - timedelta(days=30 * i)
        db_session.add(_txn(
            person, acct, amount=Decimal("-650.00"), source="email",
            txn_date=d,
            description_raw=f"{d.strftime('%d-%m-%Y')} Dear Arun, summary of your transaction",
            merchant_clean="Spotify India",
        ))
    await db_session.commit()

    await sync_recurring_series(db_session, person.id, use_llm=False)
    series = await list_series(db_session, person.id)
    spotify = [s for s in series if s.merchant_label == "Spotify India"]
    assert len(spotify) == 1
    assert spotify[0].occurrences == 3


# ── Sticky verdicts ───────────────────────────────────────────────────────────

async def test_user_verdict_is_sticky_across_resync(db_session, person_with_account):
    person, acct = person_with_account
    for i in range(3):
        db_session.add(_txn(
            person, acct, amount=Decimal("-499.00"),
            txn_date=date.today() - timedelta(days=31 * i),
            description_raw="UPI-NETFLIX-netflix@hdfcbank-AUTOPAY",
        ))
    await db_session.commit()
    await sync_recurring_series(db_session, person.id, use_llm=False)

    netflix = next(s for s in await list_series(db_session, person.id) if "Netflix" in s.merchant_label)
    await set_status(db_session, person.id, netflix.id, REJECTED)
    await db_session.commit()

    # Re-detect — the rejection must survive, metrics may refresh.
    await sync_recurring_series(db_session, person.id, use_llm=False)
    refreshed = next(s for s in await list_series(db_session, person.id) if "Netflix" in s.merchant_label)
    assert refreshed.status == REJECTED


async def test_llm_confirmed_recurring_stays_active_across_resync(db_session, person_with_account, monkeypatch):
    # Regression: once the LLM confirms an uncertain-tier series as
    # "recurring", a later re-sync (e.g. tomorrow's cron) must not silently
    # demote it back to candidate/uncertain. upsert_series only protects
    # STICKY_STATUSES, and "active" isn't one — but a genuinely-recurring,
    # variable-amount series (rent, etc.) will keep landing in the raw
    # "uncertain" tier on every run, while adjudicate_candidates never
    # revisits a series once llm_verdict is set. Without the fix this
    # reverts to candidate forever after the very first post-adjudication
    # sync (caught live in prod on 2026-08-12 — see CLAUDE.md).
    person, acct = person_with_account
    amounts = ["-30000.00", "-60000.00", "-26000.00", "-20000.00"]
    for i, amt in enumerate(amounts):
        db_session.add(_txn(
            person, acct, amount=Decimal(amt),
            txn_date=date.today() - timedelta(days=30 * i),
            description_raw="UPI-A LANDLORD-landlord@ybl-YESB-PAID",
        ))
    await db_session.commit()

    async def fake_complete_text(prompt, max_tokens):
        import json
        import re
        ids = re.findall(r'^([0-9a-f-]{36}) \|', prompt, re.M)
        return json.dumps([
            {"id": i, "verdict": "recurring", "cadence": "monthly", "category": "Rent"} for i in ids
        ])

    monkeypatch.setattr("api.services.recurring_sync.complete_text", fake_complete_text)

    stats = await sync_recurring_series(db_session, person.id, use_llm=True)
    assert stats["adjudicated"] == 1
    landlord = next(s for s in await list_series(db_session, person.id) if "Landlord" in s.merchant_label)
    assert landlord.status == "active"
    assert landlord.llm_verdict == "recurring"

    # Re-sync again with identical data — the raw tier will classify
    # "uncertain" again (same as the first pass, before adjudication), but
    # the LLM-confirmed status must survive this time.
    await sync_recurring_series(db_session, person.id, use_llm=True)
    refreshed = next(s for s in await list_series(db_session, person.id) if "Landlord" in s.merchant_label)
    assert refreshed.status == "active"
    assert refreshed.confidence == "medium"


async def test_upsert_does_not_duplicate(db_session, person_with_account):
    person, _ = person_with_account
    kw = dict(
        merchant_key="acme", merchant_label="Acme", kind="UPI", cadence="monthly",
        confidence="high", status="active", typical_amount=Decimal("100"),
        amount_varies=False, occurrences=3, months_seen=3, median_gap_days=30,
        first_seen=date.today(), last_seen=date.today(), next_expected=None,
    )
    await upsert_series(db_session, person_id=person.id, **kw)
    await upsert_series(db_session, person_id=person.id, **{**kw, "occurrences": 4})
    await db_session.commit()
    rows = (await db_session.execute(
        select(RecurringSeries).where(RecurringSeries.person_id == person.id)
    )).scalars().all()
    assert len(rows) == 1
    assert rows[0].occurrences == 4


# ── Recurring income (salary credits) ─────────────────────────────────────────

_IDBI_SALARY_SMS = (
    "IDBI Bank A/c NN26953 credited for INR 84800.00 through Net Banking. "
    "Bal INR 84800.63 (incl. of chq in clg) as of 03 DEC 18:49 hrs."
)


async def test_salary_sms_credits_surface_as_income_series(db_session, person_with_account):
    # Three monthly IDBI salary credits (positive, standard) — detection must
    # persist them as an ACTIVE income series, not an expense series.
    person, acct = person_with_account
    for i in range(3):
        db_session.add(_txn(
            person, acct, amount=Decimal("84800.00"), txn_type=TxnType.standard,
            source="sms", txn_date=date.today() - timedelta(days=30 * i),
            description_raw=_IDBI_SALARY_SMS, merchant_clean=None,
        ))
    await db_session.commit()

    stats = await sync_recurring_series(db_session, person.id, use_llm=False)
    assert stats["high"] >= 1

    series = await list_series(db_session, person.id)
    income = [s for s in series if s.direction == "income"]
    assert len(income) == 1
    sal = income[0]
    assert sal.merchant_label == "IDBI Bank credit ••6953"
    assert sal.status == "active"
    assert sal.cadence == "monthly"
    assert sal.confidence == "high"
    assert Decimal(str(sal.typical_amount)) == Decimal("84800.00")
    assert sal.occurrences == 3
    assert sal.next_expected is not None
    assert all(s.direction == "expense" for s in series if s is not sal)


async def test_salary_credits_group_across_sources(db_session, person_with_account):
    # Mixed sources: some rows carry a categorizer merchant label, others don't;
    # a salary keyword in the description must group them all under "Salary".
    person, acct = person_with_account
    rows = [
        ("ACH CR SALARY ACME TECHNOLOGIES", None),
        ("ACH CR SALARY ACME TECHNOLOGIES", "Acme Technologies"),
        ("NEFT CR SALARY ACME TECHNOLOGIES", None),
    ]
    for i, (desc, mc) in enumerate(rows):
        db_session.add(_txn(
            person, acct, amount=Decimal("120000.00"), txn_type=TxnType.standard,
            txn_date=date.today() - timedelta(days=30 * i),
            description_raw=desc, merchant_clean=mc,
        ))
    await db_session.commit()

    await sync_recurring_series(db_session, person.id, use_llm=False)
    income = [s for s in await list_series(db_session, person.id) if s.direction == "income"]
    assert len(income) == 1
    assert income[0].merchant_label == "Salary"
    assert income[0].occurrences == 3


async def test_transfers_and_refunds_are_not_recurring_income(db_session, person_with_account):
    # Moving your own money / getting refunds back repeats monthly too, but it
    # is not income.
    person, acct = person_with_account
    for i in range(3):
        d = date.today() - timedelta(days=30 * i)
        db_session.add(_txn(
            person, acct, amount=Decimal("5000.00"), txn_type=TxnType.transfer,
            txn_date=d, description_raw="ACH CR SALARY TRANSFER TO SELF",
        ))
        db_session.add(_txn(
            person, acct, amount=Decimal("499.00"), txn_type=TxnType.refund,
            txn_date=d, description_raw="UPI-NETFLIX-refund@hdfcbank",
        ))
    await db_session.commit()

    await sync_recurring_series(db_session, person.id, use_llm=False)
    assert await list_series(db_session, person.id) == []


async def test_variable_salary_lands_in_income_review_queue(db_session, person_with_account):
    # Wildly varying "salary" credits still surface — as an uncertain income
    # candidate for human review, never silently dropped.
    person, acct = person_with_account
    for i, amt in enumerate(["84800.00", "210000.00", "42000.00"]):
        db_session.add(_txn(
            person, acct, amount=Decimal(amt), txn_type=TxnType.standard,
            txn_date=date.today() - timedelta(days=30 * i),
            description_raw="NEFT CR SALARY ACME TECHNOLOGIES",
        ))
    await db_session.commit()

    stats = await sync_recurring_series(db_session, person.id, use_llm=False)
    assert stats["uncertain"] >= 1
    candidates = await list_series(db_session, person.id, statuses=["candidate"])
    assert len(candidates) == 1
    assert candidates[0].direction == "income"


async def test_income_and_expense_series_with_same_key_coexist(db_session, person_with_account):
    # upsert identity includes direction: an expense "rent" and an income
    # "rent" series are independent rows and never overwrite each other.
    person, _ = person_with_account
    kw = dict(
        merchant_key="rent", merchant_label="Rent", kind="OTHER", cadence="monthly",
        confidence="high", status="active", typical_amount=Decimal("25000"),
        amount_varies=False, occurrences=3, months_seen=3, median_gap_days=30,
        first_seen=date.today(), last_seen=date.today(), next_expected=None,
    )
    await upsert_series(db_session, person_id=person.id, direction="expense", **kw)
    await upsert_series(db_session, person_id=person.id, direction="income", **kw)
    await db_session.commit()
    rows = (await db_session.execute(
        select(RecurringSeries).where(RecurringSeries.person_id == person.id)
    )).scalars().all()
    assert sorted(r.direction for r in rows) == ["expense", "income"]
