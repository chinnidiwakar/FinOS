"""Typed tracking insights, modeled on Sure's nightly generators."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.bills import Bill
from api.models.holdings import Holding
from api.models.planning import Budget
from api.models.sure_advanced import Loan
from api.models.tracking import Insight
from api.models.transactions import Transaction, TxnType
from api.repos.holdings import get_latest_valuations
from api.services.fx import latest_rates_to_inr
from api.services.net_worth import inr_value_for_holding, unlinked_loan_liability

logger = logging.getLogger(__name__)

_EXCLUDED_FROM_SPEND = [TxnType.transfer, TxnType.cc_payment, TxnType.investment]


@dataclass
class InsightDraft:
    insight_type: str
    title: str
    body: str
    dedup_key: str
    priority: str = "medium"
    payload: dict = field(default_factory=dict)


def generate_insight_drafts(
    *,
    month: str,
    spend_this_month: Decimal,
    spend_last_month: Decimal,
    income_this_month: Decimal,
    cash_total: Decimal,
    monthly_spend_avg: Decimal,
    net_worth_now: Decimal,
    net_worth_prev: Decimal,
    savings_rate_now: Decimal,
    savings_rate_prev: Decimal,
    budgets_at_risk: list[dict],
    bills_uncovered: list[dict],
    loan_payment_changes: list[dict],
    review_count: int,
    due_bill_count: int,
    unknown_account_count: int,
) -> list[InsightDraft]:
    drafts: list[InsightDraft] = []

    if spend_last_month > 0 and spend_this_month >= spend_last_month * Decimal("1.4"):
        drafts.append(InsightDraft(
            insight_type="spending_anomaly",
            title="Spending jumped this month",
            body=f"Spend is {spend_this_month:.0f} vs {spend_last_month:.0f} last month.",
            dedup_key=f"spending_anomaly:{month}",
            priority="high",
            payload={"spend": str(spend_this_month), "prev": str(spend_last_month)},
        ))

    if income_this_month > 0 and spend_this_month > income_this_month:
        drafts.append(InsightDraft(
            insight_type="cash_flow_warning",
            title="Spending is ahead of income",
            body=f"This month's spend {spend_this_month:.0f} exceeds income {income_this_month:.0f}.",
            dedup_key=f"cash_flow_warning:{month}",
            priority="high",
        ))

    if monthly_spend_avg > 0 and cash_total >= monthly_spend_avg * 6:
        drafts.append(InsightDraft(
            insight_type="idle_cash",
            title="Cash covers more than six months of spend",
            body=f"Liquid cash {cash_total:.0f} is well above typical monthly spend.",
            dedup_key=f"idle_cash:{month}",
            priority="low",
        ))

    if net_worth_prev > 0:
        change = (net_worth_now - net_worth_prev) / net_worth_prev
        if abs(change) >= Decimal("0.05"):
            direction = "up" if change > 0 else "down"
            drafts.append(InsightDraft(
                insight_type="net_worth_milestone",
                title=f"Net worth moved {direction}",
                body=f"Net worth changed by {change * 100:.1f}% versus the prior snapshot.",
                dedup_key=f"net_worth_milestone:{month}",
                payload={"now": str(net_worth_now), "prev": str(net_worth_prev)},
            ))

    if savings_rate_prev - savings_rate_now >= Decimal("0.10"):
        drafts.append(InsightDraft(
            insight_type="savings_rate_change",
            title="Savings rate dropped",
            body="This month's savings rate is at least 10 points below the prior month.",
            dedup_key=f"savings_rate_change:{month}",
            priority="medium",
        ))

    for row in budgets_at_risk:
        cat = row.get("category") or "Budget"
        drafts.append(InsightDraft(
            insight_type="budget_at_risk",
            title=f"{cat} budget is nearly used",
            body=f"{cat} is at {row.get('pct', 0)}% of its monthly limit.",
            dedup_key=f"budget_at_risk:{month}:{cat}",
            priority="high",
            payload=row,
        ))

    for row in bills_uncovered:
        biller = row.get("biller") or "Bill"
        drafts.append(InsightDraft(
            insight_type="bill_not_covered",
            title=f"{biller} may not be covered",
            body="Cash on hand looks short of an upcoming bill.",
            dedup_key=f"bill_not_covered:{month}:{biller}",
            priority="high",
            payload={k: str(v) for k, v in row.items()},
        ))

    for row in loan_payment_changes:
        name = row.get("name") or "Loan"
        drafts.append(InsightDraft(
            insight_type="loan_payment_change",
            title=f"{name} EMI changed",
            body=f"EMI moved from {row.get('old_emi')} to {row.get('new_emi')}.",
            dedup_key=f"loan_payment_change:{name}",
            payload={k: str(v) for k, v in row.items()},
        ))

    if review_count > 0:
        drafts.append(InsightDraft(
            insight_type="needs_review",
            title=f"{review_count} transaction{'s' if review_count != 1 else ''} need category review",
            body=f"For {month}",
            dedup_key=f"needs_review:{month}",
            payload={"count": review_count, "month": month},
        ))
    if due_bill_count > 0:
        drafts.append(InsightDraft(
            insight_type="bills_due",
            title=f"{due_bill_count} bill{'s' if due_bill_count != 1 else ''} due soon or overdue",
            body="Open Bills to review upcoming payments.",
            dedup_key=f"bills_due:{month}",
            priority="high",
            payload={"count": due_bill_count},
        ))
    if unknown_account_count > 0:
        drafts.append(InsightDraft(
            insight_type="unmapped_accounts",
            title=f"{unknown_account_count} unmapped SMS/statement account{'s' if unknown_account_count != 1 else ''} detected",
            body="Link them in Settings to include all transactions.",
            dedup_key=f"unmapped_accounts:{month}",
            payload={"count": unknown_account_count},
        ))
    return drafts


def _month_bounds(month: str) -> tuple[date, date]:
    year, mon = int(month[:4]), int(month[5:7])
    start = date(year, mon, 1)
    if mon == 12:
        end = date(year + 1, 1, 1)
    else:
        end = date(year, mon + 1, 1)
    return start, end


def _prev_month(month: str) -> str:
    year, mon = int(month[:4]), int(month[5:7])
    if mon == 1:
        return f"{year - 1}-12"
    return f"{year}-{mon - 1:02d}"


async def _month_spend_income(db: AsyncSession, person_id: UUID, month: str) -> tuple[Decimal, Decimal]:
    start, end = _month_bounds(month)
    spend_q = await db.execute(
        select(func.coalesce(func.sum(Transaction.amount), 0)).where(
            Transaction.person_id == person_id,
            Transaction.txn_date >= start,
            Transaction.txn_date < end,
            Transaction.txn_type.notin_(_EXCLUDED_FROM_SPEND),
            Transaction.amount < 0,
            Transaction.nature.is_(None),
        )
    )
    income_q = await db.execute(
        select(func.coalesce(func.sum(Transaction.amount), 0)).where(
            Transaction.person_id == person_id,
            Transaction.txn_date >= start,
            Transaction.txn_date < end,
            Transaction.txn_type.notin_(_EXCLUDED_FROM_SPEND),
            Transaction.amount > 0,
            Transaction.nature.is_(None),
        )
    )
    spend = abs(Decimal(str(spend_q.scalar_one() or 0)))
    income = Decimal(str(income_q.scalar_one() or 0))
    return spend, income


async def collect_insight_inputs(db: AsyncSession, person_id: UUID, month: str | None = None) -> dict:
    month = month or date.today().strftime("%Y-%m")
    prev = _prev_month(month)
    spend_now, income_now = await _month_spend_income(db, person_id, month)
    spend_prev, income_prev = await _month_spend_income(db, person_id, prev)

    holdings = list((await db.execute(
        select(Holding).where(Holding.person_id == person_id, Holding.is_active)
    )).scalars())
    snaps = await get_latest_valuations(db, [h.id for h in holdings])
    rates = await latest_rates_to_inr(db)
    cash_types = {"savings_account", "current_account", "wallet"}
    cash_total = Decimal(0)
    assets = Decimal(0)
    liabilities = Decimal(0)
    for h in holdings:
        snap = snaps.get(h.id)
        if snap is None:
            continue
        inr, _ = inr_value_for_holding(h, snap.value, rates)
        if h.holding_type in cash_types:
            cash_total += inr
        if h.is_asset:
            assets += inr
        else:
            liabilities += inr
    loans = list((await db.execute(
        select(Loan).where(Loan.person_id == person_id)
    )).scalars())
    liabilities += unlinked_loan_liability(loans)
    net_worth_now = assets - liabilities

    savings_now = ((income_now - spend_now) / income_now) if income_now > 0 else Decimal(0)
    savings_prev = ((income_prev - spend_prev) / income_prev) if income_prev > 0 else Decimal(0)

    budgets = list((await db.execute(select(Budget).where(Budget.person_id == person_id))).scalars())
    start, end = _month_bounds(month)
    budgets_at_risk = []
    for b in budgets:
        spent_q = await db.execute(
            select(func.coalesce(func.sum(Transaction.amount), 0)).where(
                Transaction.person_id == person_id,
                Transaction.txn_date >= start,
                Transaction.txn_date < end,
                func.coalesce(Transaction.user_category, Transaction.category) == b.category,
                Transaction.amount < 0,
            )
        )
        spent = abs(Decimal(str(spent_q.scalar_one() or 0)))
        if b.monthly_limit > 0:
            pct = int((spent / b.monthly_limit) * 100)
            if pct >= (b.alert_threshold_pct or 80):
                budgets_at_risk.append({"category": b.category, "pct": pct})

    today = date.today()
    bills = list((await db.execute(
        select(Bill).where(Bill.person_id == person_id, Bill.status == "open")
    )).scalars())
    due_bills = [b for b in bills if b.due_date <= today + timedelta(days=7)]
    bills_uncovered = []
    for b in due_bills:
        amount = Decimal(str(b.amount_due or 0))
        if cash_total < amount:
            bills_uncovered.append({"biller": b.biller, "amount": amount})

    review_count = (await db.execute(
        select(func.count()).select_from(Transaction).where(
            Transaction.person_id == person_id,
            Transaction.needs_review.is_(True),
        )
    )).scalar_one()

    unknown_account_count = 0
    try:
        from api.routes.v1.ingest import unknown_accounts
        unknown = await unknown_accounts(person_id, db)
        unknown_account_count = len(unknown or [])
    except Exception:
        unknown_account_count = 0

    return dict(
        month=month,
        spend_this_month=spend_now,
        spend_last_month=spend_prev,
        income_this_month=income_now,
        cash_total=cash_total,
        monthly_spend_avg=spend_prev or spend_now,
        net_worth_now=net_worth_now,
        net_worth_prev=net_worth_now,  # history snapshot filled below if available
        savings_rate_now=savings_now,
        savings_rate_prev=savings_prev,
        budgets_at_risk=budgets_at_risk,
        bills_uncovered=bills_uncovered,
        loan_payment_changes=[],
        review_count=int(review_count or 0),
        due_bill_count=len(due_bills),
        unknown_account_count=unknown_account_count,
    )


async def refresh_insights_for_person(db: AsyncSession, person_id: UUID) -> list[Insight]:
    inputs = await collect_insight_inputs(db, person_id)
    try:
        from api.routes.v1.investments import get_net_worth_history
        history = await get_net_worth_history(db=db, person_id=person_id)
        if len(history) >= 2:
            inputs["net_worth_prev"] = Decimal(str(history[-2].net_worth))
            inputs["net_worth_now"] = Decimal(str(history[-1].net_worth))
    except Exception:
        logger.debug("insights: net worth history unavailable", exc_info=True)

    drafts = generate_insight_drafts(**inputs)
    seen_keys = {d.dedup_key for d in drafts}
    existing_rows = list((await db.execute(
        select(Insight).where(Insight.person_id == person_id)
    )).scalars())
    existing_by_key = {row.dedup_key: row for row in existing_rows}

    for draft in drafts:
        row = existing_by_key.get(draft.dedup_key)
        if row is None:
            db.add(Insight(
                id=uuid4(),
                person_id=person_id,
                insight_type=draft.insight_type,
                priority=draft.priority,
                status="active",
                title=draft.title,
                body=draft.body,
                dedup_key=draft.dedup_key,
                payload=draft.payload,
            ))
            continue

        unchanged = (
            row.payload == draft.payload
            and row.title == draft.title
            and row.body == draft.body
        )
        row.insight_type = draft.insight_type
        row.priority = draft.priority
        row.title = draft.title
        row.body = draft.body
        row.payload = draft.payload
        # Keep a user's acknowledgement when the same signal comes back
        # unchanged. Resurface only if the numbers moved or the condition
        # had expired on its own.
        if row.status == "acknowledged" and unchanged:
            continue
        row.status = "active"
        row.acknowledged_at = None

    for row in existing_rows:
        if row.status == "active" and row.dedup_key not in seen_keys:
            row.status = "expired"
    await db.commit()

    return list((await db.execute(
        select(Insight)
        .where(Insight.person_id == person_id, Insight.status == "active")
        .order_by(Insight.created_at.desc())
    )).scalars())


async def acknowledge_insight(db: AsyncSession, person_id: UUID, insight_id: UUID) -> Insight | None:
    row = (await db.execute(
        select(Insight).where(Insight.id == insight_id, Insight.person_id == person_id)
    )).scalar_one_or_none()
    if row is None:
        return None
    row.status = "acknowledged"
    row.acknowledged_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(row)
    return row


async def run_insights_job() -> None:
    from api.core.database import AsyncSessionLocal
    from api.models.persons import Person

    async with AsyncSessionLocal() as db:
        person_ids = list((await db.execute(select(Person.id).where(Person.is_active))).scalars())
    for pid in person_ids:
        async with AsyncSessionLocal() as db:
            try:
                await refresh_insights_for_person(db, pid)
            except Exception:
                logger.exception("insights job failed for %s", pid)
