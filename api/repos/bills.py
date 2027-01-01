"""
Bills repository — the single enforcement point for person_id scoping on bills
(CLAUDE.md rule 4).

Write path (upsert_bill) is used by the statement parsers and the recurring
materializer. Read/lifecycle path (get_bill, mark_paid, dismiss) backs the
/v1/bills API and the reconciliation service.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.bills import Bill

RECENTLY_SETTLED_DAYS = 30  # how long a paid/dismissed bill stays visible after due_date


def _amount_increased_materially(old_amount: Decimal, new_amount: Decimal, *, tol: float = 0.02) -> bool:
    """
    True if new_amount is high enough above old_amount that a payment which
    settled old_amount can no longer plausibly cover it.

    Directional on purpose: a downward revision never reopens a paid bill —
    a payment that already covered the (larger) original amount still covers
    a corrected, smaller one, so there's no real balance to hide in that
    case; reopening it would just spuriously flag an already-settled bill as
    due again (and reconcile_bills's overpayment ceiling means it likely
    couldn't even re-match its own old payment to get back to "paid").

    Tolerance mirrors services/bills.py::_amounts_match, duplicated rather
    than imported: repos sits below services (services/bills.py imports
    upsert_bill from here), so importing back would cycle.
    """
    old_amount, new_amount = abs(Decimal(old_amount)), abs(Decimal(new_amount))
    diff = new_amount - old_amount
    return diff > Decimal("1") and diff / new_amount > Decimal(str(tol))


async def upsert_bill(
    db: AsyncSession,
    *,
    person_id: UUID,
    kind: str,
    biller: str,
    due_date: date,
    amount_due: Decimal,
    min_due: Decimal | None = None,
    account_id: UUID | None = None,
    statement_period: str | None = None,
    source: str = "email",
    source_ref: str | None = None,
    category: str | None = None,
) -> Bill:
    """
    Insert or update a bill row identified by (person_id, kind, biller, due_date).

    On conflict: refresh amount_due, min_due, statement_period, source_ref,
    category so a re-ingested statement updates the amounts (e.g. revised
    statement). The status is NOT reset — if the user already dismissed/paid
    it, we respect that — UNLESS the bill was auto-reconciled to a specific
    bank transaction (paid_txn_id set) and the refreshed amount rose enough
    that the transaction no longer plausibly covers it: that transaction
    can't have paid a total it never matched, so silently keeping "paid"
    would hide a real outstanding balance. Reopen it instead (clearing
    paid_txn_id/paid_at) so the next reconcile_bills pass — which runs inline
    right after every ingest — gets a fair shot at the corrected amount.
    (Prod incident 2026-08-03: an ICICI CC bill's amount jumped from an
    earlier, already-settled figure to the real statement total while still
    flagged paid against the old, smaller one.) This check is one-directional
    — a revision *down* never reopens the bill, since a payment that covered
    the old, larger amount still covers a smaller corrected one. A bill the
    user paid/dismissed manually (paid_txn_id is None — no specific
    transaction to invalidate) is never touched here, same as before.
    """
    res = await db.execute(
        select(Bill).where(
            Bill.person_id == person_id,
            Bill.kind == kind,
            Bill.biller == biller,
            Bill.due_date == due_date,
        )
    )
    existing = res.scalar_one_or_none()

    # Cross-source consolidation: the same bill often arrives from more than one
    # source (a DISCOM's own alert, an aggregator like OneCard, Amazon Pay) and
    # each names the biller differently ("Southern Power Distribution Company of
    # Telangana Limited ••100336972" vs "TSSPDCL ••100336972"). The `••<account
    # ref>` suffix is the bill's identity — the exact join key
    # settle_bill_by_account already matches on — so a same-kind, same-due-date
    # bill carrying that suffix IS the same bill: refresh it in place instead of
    # inserting a second row that clutters the Bills page. Scoped to utility
    # bills on purpose (cc_statement/subscription billers have their own exact
    # keys, and over-merging those would hide real bills).
    if existing is None and kind == "utility" and "••" in biller:
        ref = biller.rsplit("••", 1)[1].strip()
        if ref:
            safe_ref = ref.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
            res = await db.execute(
                select(Bill).where(
                    Bill.person_id == person_id,
                    Bill.kind == kind,
                    Bill.status == "open",
                    Bill.due_date == due_date,
                    Bill.biller.like(f"%••{safe_ref}", escape="\\"),
                )
            )
            existing = res.scalars().first()

    if existing is not None:
        if (
            existing.status == "paid"
            and existing.paid_txn_id is not None
            and _amount_increased_materially(existing.amount_due, amount_due)
        ):
            existing.status = "open"
            existing.paid_txn_id = None
            existing.paid_at = None
        existing.amount_due = amount_due
        if min_due is not None:
            existing.min_due = min_due
        if statement_period:
            existing.statement_period = statement_period
        if source_ref:
            existing.source_ref = source_ref
        if account_id:
            existing.account_id = account_id
        if category:
            existing.category = category
        await db.flush()
        return existing

    bill = Bill(
        person_id=person_id,
        kind=kind,
        category=category,
        biller=biller,
        due_date=due_date,
        amount_due=amount_due,
        min_due=min_due,
        account_id=account_id,
        statement_period=statement_period,
        source=source,
        source_ref=source_ref,
        status="open",
    )
    db.add(bill)
    await db.flush()
    return bill


async def list_open(
    db: AsyncSession,
    person_id: UUID,
    *,
    kind: str | None = None,
    account_id: UUID | None = None,
) -> list[Bill]:
    """Return open bills for a person, ordered by due_date."""
    stmt = (
        select(Bill)
        .where(Bill.person_id == person_id, Bill.status == "open")
        .order_by(Bill.due_date)
    )
    if kind:
        stmt = stmt.where(Bill.kind == kind)
    if account_id:
        stmt = stmt.where(Bill.account_id == account_id)
    res = await db.execute(stmt)
    return list(res.scalars())


async def list_recent(
    db: AsyncSession,
    person_id: UUID,
    *,
    kind: str | None = None,
) -> list[Bill]:
    """
    Open bills (any due date) plus bills settled (paid/dismissed) in the last
    RECENTLY_SETTLED_DAYS — so a CC bill that just got auto-reconciled stays
    visible long enough to show *when* it was paid, instead of vanishing the
    moment its status flips.
    """
    cutoff = date.today() - timedelta(days=RECENTLY_SETTLED_DAYS)
    stmt = (
        select(Bill)
        .where(
            Bill.person_id == person_id,
            or_(Bill.status == "open", Bill.due_date >= cutoff),
        )
        .order_by(Bill.due_date)
    )
    if kind:
        stmt = stmt.where(Bill.kind == kind)
    res = await db.execute(stmt)
    return list(res.scalars())


async def list_recent_paid(
    db: AsyncSession, person_id: UUID, *, kind: str, biller: str, exclude_id: UUID, limit: int = 3
) -> list[Bill]:
    """Most recent paid bills for the same (kind, biller), most recent first — used to spot amount anomalies."""
    res = await db.execute(
        select(Bill)
        .where(
            Bill.person_id == person_id,
            Bill.kind == kind,
            Bill.biller == biller,
            Bill.status == "paid",
            Bill.id != exclude_id,
        )
        .order_by(desc(Bill.due_date))
        .limit(limit)
    )
    return list(res.scalars())


async def get_bill(db: AsyncSession, person_id: UUID, bill_id: UUID) -> Bill | None:
    """Fetch a single bill, person-scoped."""
    res = await db.execute(
        select(Bill).where(Bill.id == bill_id, Bill.person_id == person_id)
    )
    return res.scalar_one_or_none()


async def mark_paid(
    db: AsyncSession,
    person_id: UUID,
    bill_id: UUID,
    *,
    txn_id: UUID | None = None,
    paid_at: datetime | None = None,
    source_ref: str | None = None,
) -> Bill | None:
    """
    Mark a bill paid, optionally linking the reconciling transaction.

    `paid_at` defaults to now — correct for a manual "mark paid" click, where
    the user is acting in the moment. Auto-reconciliation should instead pass
    the linked transaction's actual txn_date, since the sweep that finds it
    may run long after the real payment (e.g. a backlog being swept for the
    first time) — using "now" there would show a misleading paid-on date.

    `source_ref`, when given, overwrites the bill's source_ref with a
    settlement-provenance marker (e.g. "amazonpay:<bbps_ref>" from
    settle_bill_by_account) — the field otherwise holds a creation-time
    dedup key, but nothing reads it for that purpose after a bill is paid,
    so reusing it here lets the UI distinguish "settled from a first-party
    payment confirmation" from "matched to a bank transaction" (paid_txn_id
    set) from "user clicked Paid manually" (neither).
    """
    bill = await get_bill(db, person_id, bill_id)
    if bill is None:
        return None
    bill.status = "paid"
    bill.paid_txn_id = txn_id
    bill.paid_at = paid_at or datetime.now(timezone.utc)
    if source_ref is not None:
        bill.source_ref = source_ref
    await db.flush()
    return bill


async def dismiss(db: AsyncSession, person_id: UUID, bill_id: UUID) -> Bill | None:
    """Dismiss a bill (user does not want to be reminded)."""
    bill = await get_bill(db, person_id, bill_id)
    if bill is None:
        return None
    bill.status = "dismissed"
    await db.flush()
    return bill


async def reopen(db: AsyncSession, person_id: UUID, bill_id: UUID) -> Bill | None:
    """Reopen a paid or dismissed bill back to open status (opt out of auto-reconcile)."""
    bill = await get_bill(db, person_id, bill_id)
    if bill is None:
        return None
    bill.status = "open"
    bill.paid_txn_id = None
    bill.paid_at = None
    bill.snoozed_until = None
    bill.auto_reconcile = False
    await db.flush()
    return bill


async def set_snooze(
    db: AsyncSession, person_id: UUID, bill_id: UUID, until: date | None
) -> Bill | None:
    """Snooze reminders until `until` (inclusive), or clear the snooze with None."""
    bill = await get_bill(db, person_id, bill_id)
    if bill is None:
        return None
    bill.snoozed_until = until
    await db.flush()
    return bill


async def mark_skipped(db: AsyncSession, person_id: UUID, bill_id: UUID) -> Bill | None:
    """Skip this occurrence (no reminders; kept out of overdue counts)."""
    bill = await get_bill(db, person_id, bill_id)
    if bill is None:
        return None
    bill.status = "skipped"
    bill.snoozed_until = None
    await db.flush()
    return bill
