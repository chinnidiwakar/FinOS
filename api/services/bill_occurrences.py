"""Bill occurrence engine: payment candidates, reject memory, price history, calendar."""

from __future__ import annotations

import calendar as _calendar
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.bill_occurrences import PaycheckSchedule, RejectedBillPayment
from api.models.bills import Bill
from api.models.transactions import Transaction, TxnType
from api.repos.bills import get_bill, mark_paid
from api.services.bills import (
    MAX_OVERPAYMENT,
    _amounts_match,
    _statement_period_end,
    display_status,
    materialize_recurring_bills,
    series_tolerance,
)
from api.services.recurring import normalize_merchant

VALID_CADENCES = {"monthly", "biweekly", "weekly"}


class BillOccurrenceError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def biller_base(biller: str) -> str:
    return (biller or "").split("••")[0].strip().lower()


def expand_paycheck_dates(
    next_date: date, cadence: str, from_date: date, to_date: date
) -> list[date]:
    if cadence not in VALID_CADENCES:
        cadence = "monthly"
    out: list[date] = []
    if cadence in {"weekly", "biweekly"}:
        step = timedelta(days=7 if cadence == "weekly" else 14)
        d = next_date
        guard = 0
        while d <= to_date and guard < 3000:
            if d >= from_date:
                out.append(d)
            d += step
            guard += 1
        return out
    anchor = next_date.day
    y, m = next_date.year, next_date.month
    guard = 0
    while guard < 600:
        last = _calendar.monthrange(y, m)[1]
        d = date(y, m, min(anchor, last))
        if d > to_date:
            break
        if d >= from_date and d >= next_date:
            out.append(d)
        m += 1
        if m > 12:
            y += 1
            m = 1
        guard += 1
    return out


async def _history_tolerance(db: AsyncSession, person_id: UUID, bill: Bill) -> Decimal:
    rows = (
        await db.execute(
            select(Bill.amount_due).where(
                Bill.person_id == person_id,
                Bill.kind == bill.kind,
                Bill.biller == bill.biller,
                Bill.status == "paid",
            )
        )
    ).scalars().all()
    return series_tolerance([Decimal(str(a)) for a in rows])


async def _rejected_txn_ids(db: AsyncSession, person_id: UUID, bill_id: UUID) -> set[UUID]:
    rows = (
        await db.execute(
            select(RejectedBillPayment.txn_id).where(
                RejectedBillPayment.person_id == person_id,
                RejectedBillPayment.bill_id == bill_id,
            )
        )
    ).scalars().all()
    return set(rows)


async def _claimed_by_other_bills(db: AsyncSession, person_id: UUID, bill_id: UUID) -> set[UUID]:
    rows = (
        await db.execute(
            select(Bill.paid_txn_id).where(
                Bill.person_id == person_id,
                Bill.paid_txn_id.isnot(None),
                Bill.id != bill_id,
            )
        )
    ).scalars().all()
    return {r for r in rows if r is not None}


def _bill_window(bill: Bill) -> tuple[date, date]:
    if bill.kind == "cc_statement":
        lo = bill.due_date - timedelta(days=45)
        period_end = _statement_period_end(bill.statement_period)
        if period_end is not None and period_end > lo:
            lo = period_end
        return lo, bill.due_date + timedelta(days=15)
    return bill.due_date - timedelta(days=7), bill.due_date + timedelta(days=7)


def _merchant_matches(bill: Bill, txn: Transaction) -> bool:
    base = biller_base(bill.biller)
    if not base:
        return False
    norm = normalize_merchant(txn.description_raw)
    key = norm[1].lower() if norm else (txn.merchant_clean or "").lower()
    key = key.removeprefix("upi_").removeprefix("upi-")
    haystack = f"{key} {(txn.merchant_clean or '').lower()} {(txn.description_raw or '').lower()}"
    return bool(key) and (base in haystack or key in base)


async def payment_candidates(
    db: AsyncSession, person_id: UUID, bill_id: UUID, limit: int = 5
) -> list[dict]:
    bill = await get_bill(db, person_id, bill_id)
    if bill is None:
        raise BillOccurrenceError(404, "Bill not found")
    lo, hi = _bill_window(bill)
    txns = list(
        (
            await db.execute(
                select(Transaction)
                .where(
                    Transaction.person_id == person_id,
                    Transaction.txn_date >= lo,
                    Transaction.txn_date <= hi,
                    Transaction.amount != 0,
                )
                .order_by(Transaction.txn_date.desc())
            )
        ).scalars()
    )
    claimed = await _claimed_by_other_bills(db, person_id, bill_id)
    rejected = await _rejected_txn_ids(db, person_id, bill_id)
    tol = await _history_tolerance(db, person_id, bill)
    rank = {"high": 0, "medium": 1, "low": 2}
    results: list[tuple[dict, int, float, int]] = []

    floor = abs(bill.min_due) if bill.min_due else abs(bill.amount_due) * Decimal("0.5")
    ceiling = abs(bill.amount_due) * MAX_OVERPAYMENT

    for t in txns:
        if t.id in claimed or t.id in rejected:
            continue
        confidence: str | None = None
        reason = ""
        if bill.kind == "cc_statement":
            if t.txn_type == TxnType.cc_payment and t.amount > 0 and (
                not bill.account_id or t.account_id == bill.account_id
            ):
                amt = abs(t.amount)
                if not (floor <= amt <= ceiling):
                    continue
                exact = _amounts_match(amt, bill.amount_due, tol=float(tol))
                confidence = "high" if exact else "medium"
                reason = "Card payment credited on the card" + (" · amount matches" if exact else " · within statement range")
            elif t.txn_type == TxnType.cc_payment and t.amount < 0:
                if not _amounts_match(abs(t.amount), bill.amount_due, tol=float(tol)):
                    continue
                confidence = "medium"
                reason = "Outgoing card payment from another account · amount matches"
        else:
            if t.amount >= 0:
                continue
            if not _amounts_match(t.amount, bill.amount_due, tol=float(tol)):
                continue
            if not _merchant_matches(bill, t):
                continue
            confidence = "high" if _amounts_match(t.amount, bill.amount_due) else "medium"
            reason = "Matches biller name and amount"
        if confidence is None:
            continue
        diff = float(abs(abs(Decimal(str(t.amount))) - abs(Decimal(str(bill.amount_due)))))
        gap = abs((t.txn_date - bill.due_date).days)
        results.append(
            (
                {
                    "txn_id": t.id,
                    "txn_date": t.txn_date,
                    "amount": t.amount,
                    "description": t.merchant_clean or t.description_raw,
                    "confidence": confidence,
                    "reason": reason,
                },
                rank[confidence],
                diff,
                gap,
            )
        )
    results.sort(key=lambda r: (r[1], r[2], r[3]))
    return [r[0] for r in results[:limit]]


async def confirm_bill_payment(
    db: AsyncSession, person_id: UUID, bill_id: UUID, txn_id: UUID
) -> Bill:
    bill = await get_bill(db, person_id, bill_id)
    if bill is None:
        raise BillOccurrenceError(404, "Bill not found")
    if bill.status == "paid":
        raise BillOccurrenceError(409, "Bill is already paid")
    txn = (
        await db.execute(
            select(Transaction).where(
                Transaction.id == txn_id, Transaction.person_id == person_id
            )
        )
    ).scalar_one_or_none()
    if txn is None:
        raise BillOccurrenceError(404, "Transaction not found")
    paid_at = datetime.combine(txn.txn_date, time.min, tzinfo=timezone.utc)
    paid = await mark_paid(db, person_id, bill_id, txn_id=txn.id, paid_at=paid_at)
    await db.commit()
    await db.refresh(paid)
    return paid


async def reject_bill_payment(
    db: AsyncSession, person_id: UUID, bill_id: UUID, txn_id: UUID
) -> None:
    bill = await get_bill(db, person_id, bill_id)
    if bill is None:
        raise BillOccurrenceError(404, "Bill not found")
    txn = (
        await db.execute(
            select(Transaction.id).where(
                Transaction.id == txn_id, Transaction.person_id == person_id
            )
        )
    ).scalar_one_or_none()
    if txn is None:
        raise BillOccurrenceError(404, "Transaction not found")
    await db.execute(
        pg_insert(RejectedBillPayment)
        .values(person_id=person_id, bill_id=bill_id, txn_id=txn_id)
        .on_conflict_do_nothing()
    )
    await db.commit()


async def price_history(
    db: AsyncSession, person_id: UUID, bill_id: UUID, limit: int = 12
) -> list[dict]:
    bill = await get_bill(db, person_id, bill_id)
    if bill is None:
        raise BillOccurrenceError(404, "Bill not found")
    base = biller_base(bill.biller)
    rows = list(
        (
            await db.execute(
                select(Bill)
                .where(
                    Bill.person_id == person_id,
                    Bill.kind == bill.kind,
                    Bill.due_date <= bill.due_date,
                )
                .order_by(Bill.due_date.desc(), Bill.id)
            )
        ).scalars()
    )
    series = [b for b in rows if biller_base(b.biller) == base][:limit]
    series.reverse()
    out: list[dict] = []
    prev_amount: Decimal | None = None
    today = date.today()
    for b in series:
        amount = Decimal(str(b.amount_due))
        delta = None
        if prev_amount is not None and prev_amount > 0:
            delta = round(float((amount - prev_amount) / prev_amount * 100), 1)
        out.append(
            {
                "bill_id": b.id,
                "due_date": b.due_date,
                "amount_due": amount,
                "status": display_status(b, today),
                "paid_at": b.paid_at,
                "delta_pct": delta,
            }
        )
        prev_amount = amount
    return out


async def calendar_events(
    db: AsyncSession, person_id: UUID, from_date: date, to_date: date
) -> list[dict]:
    if from_date > to_date:
        raise BillOccurrenceError(422, "from must be on or before to")
    try:
        await materialize_recurring_bills(db, person_id)
    except Exception:
        pass
    today = date.today()
    bills = list(
        (
            await db.execute(
                select(Bill)
                .where(
                    Bill.person_id == person_id,
                    Bill.status == "open",
                    Bill.due_date >= from_date,
                    Bill.due_date <= to_date,
                )
                .order_by(Bill.due_date, Bill.biller)
            )
        ).scalars()
    )
    events: list[dict] = []
    for b in bills:
        events.append(
            {
                "date": b.due_date,
                "type": "bill",
                "bill_id": b.id,
                "paycheck_id": None,
                "title": b.biller,
                "amount": Decimal(str(b.amount_due)),
                "status": display_status(b, today),
                "bill_type": b.bill_type or "bill",
                "installment_no": b.installment_no,
                "installment_total": b.installment_total,
                "account_id": b.account_id,
            }
        )
    paychecks = list(
        (
            await db.execute(
                select(PaycheckSchedule)
                .where(
                    PaycheckSchedule.person_id == person_id,
                    PaycheckSchedule.is_active.is_(True),
                )
                .order_by(PaycheckSchedule.next_date)
            )
        ).scalars()
    )
    for p in paychecks:
        for d in expand_paycheck_dates(p.next_date, p.cadence, from_date, to_date):
            events.append(
                {
                    "date": d,
                    "type": "paycheck",
                    "bill_id": None,
                    "paycheck_id": p.id,
                    "title": p.label,
                    "amount": Decimal(str(p.amount)),
                    "status": "planned",
                    "bill_type": "income",
                    "installment_no": None,
                    "installment_total": None,
                    "account_id": p.account_id,
                }
            )
    events.sort(key=lambda e: (e["date"], 0 if e["type"] == "paycheck" else 1, e["title"]))
    return events
