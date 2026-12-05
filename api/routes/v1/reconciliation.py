from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, Query
from sqlalchemy import select

from api.core.deps import DB, PersonID
from api.models.transactions import Transaction, TxnType
from api.repos.holdings import get_valuations_as_of, list_holdings
from api.schemas.reconciliation import (
    AccountReconciliation,
    ReconciliationSummary,
    SuspiciousTransfer,
)

router = APIRouter()

# Same exclusion list as /spend — money tagged with one of these must not be
# counted as income/spend (see CLAUDE.md "Never break" #1).
_EXCLUDED = [TxnType.transfer, TxnType.cc_payment, TxnType.investment]

# A balance snapshot within this many days of the boundary date counts as
# "verified" for that boundary; further away (but present) is "stale";
# nothing at or before the boundary at all is "missing".
_FRESHNESS_DAYS = 7

# A transfer's matching leg must land on another of the person's holdings
# within this many days and within this amount tolerance, or it's flagged.
_MATCH_DAYS = 3
_MATCH_AMOUNT_TOLERANCE = Decimal("1")


def _quality(as_of: date | None, boundary: date) -> str:
    if as_of is None:
        return "missing"
    if abs((as_of - boundary).days) <= _FRESHNESS_DAYS:
        return "verified"
    return "stale"


@router.get("/summary", response_model=ReconciliationSummary)
async def get_reconciliation_summary(
    db: DB,
    person_id: PersonID,
    from_: date = Query(alias="from"),
    to: date = Query(),
):
    # ── Income / spend / net savings — same shape as /spend/summary ──────────
    base = (
        select(Transaction)
        .where(Transaction.person_id == person_id)
        .where(Transaction.txn_date >= from_)
        .where(Transaction.txn_date <= to)
    )

    income_spend_rows = (
        await db.execute(
            base.where(Transaction.txn_type.notin_(_EXCLUDED)).where(Transaction.nature.is_(None))
        )
    ).scalars().all()
    income = sum((t.amount for t in income_spend_rows if t.amount > 0), Decimal(0))
    spend = -sum((t.amount for t in income_spend_rows if t.amount < 0), Decimal(0))
    net_savings = income - spend

    # "Not my money" flows still move cash between the real accounts, so they must
    # enter the expected-delta bridge or they'd surface as residual. counterparty_net
    # is the signed sum of every counterparty row in the period: a deposit I'm only
    # holding (+) is offset by the payable it creates in net worth, but on the cash
    # bridge it simply adds to expected Δcash.
    counterparty_rows = (
        await db.execute(base.where(Transaction.nature.isnot(None)))
    ).scalars().all()
    counterparty_net = sum((t.amount for t in counterparty_rows), Decimal(0))

    investment_rows = (
        await db.execute(base.where(Transaction.txn_type == TxnType.investment))
    ).scalars().all()
    investment_outflow = -sum((t.amount for t in investment_rows if t.amount < 0), Decimal(0))

    # CC-payment outflow: bank-side debit leg only. The card-side positive
    # acknowledgment leg is always amount>0, so the amount<0 filter alone
    # already excludes it — see docs/ctx/reconciliation.md.
    cc_rows = (
        await db.execute(base.where(Transaction.txn_type == TxnType.cc_payment))
    ).scalars().all()
    cc_payment_outflow = -sum((t.amount for t in cc_rows if t.amount < 0), Decimal(0))

    expected_delta_cash = net_savings - investment_outflow - cc_payment_outflow + counterparty_net

    # ── Per-account real balance change (excludes credit_card — a liability,
    # not cash) ────────────────────────────────────────────────────────────────
    all_accounts = await list_holdings(db, person_id, only_accounts=True)
    cash_holdings = [h for h in all_accounts if h.holding_type != "credit_card"]
    holding_ids = [h.id for h in cash_holdings]

    opening_snaps = await get_valuations_as_of(db, holding_ids, from_)
    closing_snaps = await get_valuations_as_of(db, holding_ids, to)

    accounts: list[AccountReconciliation] = []
    actual_delta_cash = Decimal(0)
    is_partial = False

    for h in cash_holdings:
        opening = opening_snaps.get(h.id)
        closing = closing_snaps.get(h.id)
        opening_quality = _quality(opening.as_of_date if opening else None, from_)
        closing_quality = _quality(closing.as_of_date if closing else None, to)

        delta = None
        if opening_quality == "verified" and closing_quality == "verified":
            delta = closing.value - opening.value
            actual_delta_cash += delta
        else:
            is_partial = True

        accounts.append(AccountReconciliation(
            holding_id=h.id,
            nickname=h.nickname,
            institution=h.institution,
            opening_balance=opening.value if opening else None,
            opening_as_of=opening.as_of_date if opening else None,
            opening_quality=opening_quality,
            closing_balance=closing.value if closing else None,
            closing_as_of=closing.as_of_date if closing else None,
            closing_quality=closing_quality,
            delta=delta,
        ))

    residual = None if is_partial else actual_delta_cash - expected_delta_cash

    # ── Suspicious transfers: txn_type='transfer' with no matching opposite
    # leg on any of the person's OTHER holdings — the automated version of
    # the manual cross-referencing that caught real gaps this way (see
    # docs/ctx/reconciliation.md). Matched against ANY txn_type on the other
    # leg, not just 'transfer' — a legitimate self-transfer's other leg can
    # land as 'standard' if that account's categorizer never saw a transfer
    # rule fire (this happened for real with an untracked-until-recently
    # account).
    # ──────────────────────────────────────────────────────────────────────────
    transfer_rows = (
        await db.execute(base.where(Transaction.txn_type == TxnType.transfer))
    ).scalars().all()

    window_start = from_ - timedelta(days=_MATCH_DAYS)
    window_end = to + timedelta(days=_MATCH_DAYS)
    candidates = (
        await db.execute(
            select(Transaction)
            .where(Transaction.person_id == person_id)
            .where(Transaction.txn_date >= window_start)
            .where(Transaction.txn_date <= window_end)
        )
    ).scalars().all()

    nickname_by_id = {h.id: h.nickname for h in await list_holdings(db, person_id)}

    suspicious: list[SuspiciousTransfer] = []
    for t in transfer_rows:
        matched = any(
            c.account_id != t.account_id
            and abs(c.txn_date - t.txn_date).days <= _MATCH_DAYS
            and abs((c.amount + t.amount)) <= _MATCH_AMOUNT_TOLERANCE
            for c in candidates
        )
        if not matched:
            suspicious.append(SuspiciousTransfer(
                id=t.id,
                txn_date=t.txn_date,
                description_raw=t.description_raw,
                amount=t.amount,
                account_nickname=nickname_by_id.get(t.account_id, "Unknown"),
            ))

    return ReconciliationSummary(
        period_from=from_,
        period_to=to,
        income=income,
        spend=spend,
        net_savings=net_savings,
        investment_outflow=investment_outflow,
        cc_payment_outflow=cc_payment_outflow,
        counterparty_net=counterparty_net,
        expected_delta_cash=expected_delta_cash,
        actual_delta_cash=None if is_partial else actual_delta_cash,
        is_partial=is_partial,
        residual=residual,
        accounts=accounts,
        suspicious_transfers=sorted(suspicious, key=lambda s: s.txn_date),
    )
