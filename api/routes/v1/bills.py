"""
Bills / reminders routes.

GET  /v1/bills          — open bills with derived status + days_until_due
GET  /v1/bills/summary  — counts/totals for the dashboard card
POST /v1/bills          — manual bill
PATCH /v1/bills/{id}    — mark paid / dismiss
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query

from api.core.deps import DB, PersonID
from api.repos import bill_digests
from api.repos import bills as repo
from api.schemas.bills import (
    BillAnomalyRead,
    BillCreate,
    BillDigestRead,
    BillPatch,
    BillRead,
    BillsSummary,
    CalendarEventRead,
    ConfirmBillPaymentRequest,
    PaymentCandidateRead,
    PriceHistoryEntry,
    RejectBillPaymentRequest,
)
from api.services import bill_occurrences as occ
from api.services.bills import days_until_due, display_status

router = APIRouter()


def _paid_via(bill) -> str | None:
    if bill.status != "paid":
        return None
    if bill.paid_txn_id:
        return "bank_transaction"
    if bill.source_ref and bill.source_ref.startswith("amazonpay"):
        return "amazon_pay"
    return "manual"


def _to_read(bill, today: date) -> BillRead:
    return BillRead(
        id=bill.id,
        kind=bill.kind,
        category=bill.category,
        biller=bill.biller,
        account_id=bill.account_id,
        amount_due=bill.amount_due,
        min_due=bill.min_due,
        due_date=bill.due_date,
        statement_period=bill.statement_period,
        status=bill.status,
        display_status=display_status(bill, today),
        days_until_due=days_until_due(bill, today),
        source=bill.source,
        paid_txn_id=bill.paid_txn_id,
        paid_at=bill.paid_at,
        paid_via=_paid_via(bill),
        updated_at=bill.updated_at,
        bill_type=bill.bill_type or "bill",
        snoozed_until=bill.snoozed_until,
        is_snoozed=display_status(bill, today) == "snoozed",
        installment_no=bill.installment_no,
        installment_total=bill.installment_total,
    )


@router.get("", response_model=list[BillRead])
async def list_bills(person_id: PersonID, db: DB, kind: str | None = None):
    """Open bills + anything settled in the last `repo.RECENTLY_SETTLED_DAYS` days."""
    today = date.today()
    bills = await repo.list_recent(db, person_id, kind=kind)
    return [_to_read(b, today) for b in bills]


@router.get("/digest", response_model=BillDigestRead)
async def bill_digest(person_id: PersonID, db: DB):
    text = await bill_digests.get_today(db, person_id, date.today())
    return BillDigestRead(text=text)


@router.get("/summary", response_model=BillsSummary)
async def bills_summary(person_id: PersonID, db: DB):
    today = date.today()
    open_bills = await repo.list_open(db, person_id)
    overdue = [b for b in open_bills if display_status(b, today) == "overdue"]
    due_soon = [b for b in open_bills if display_status(b, today) == "due_soon"]
    return BillsSummary(
        open_count=len(open_bills),
        overdue_count=len(overdue),
        due_soon_count=len(due_soon),
        overdue_total=sum((b.amount_due for b in overdue), Decimal(0)),
        due_soon_total=sum((b.amount_due for b in due_soon), Decimal(0)),
    )


@router.get("/anomalies", response_model=list[BillAnomalyRead])
async def bill_anomalies(person_id: PersonID, db: DB):
    """Open bills whose amount due is >25% above their trailing average."""
    from api.services.bills import _amount_anomalies

    open_bills = await repo.list_open(db, person_id)
    anomalies = await _amount_anomalies(db, person_id, open_bills)
    return [
        BillAnomalyRead(
            bill_id=bill.id,
            biller=bill.biller,
            due_date=bill.due_date,
            amount_due=bill.amount_due,
            pct_over=float(pct),
        )
        for bill, pct in anomalies
    ]


@router.post("", response_model=BillRead, status_code=201)
async def create_bill(body: BillCreate, person_id: PersonID, db: DB):
    bill = await repo.upsert_bill(
        db,
        person_id=person_id,
        kind=body.kind,
        category=body.category,
        biller=body.biller,
        due_date=body.due_date,
        amount_due=body.amount_due,
        min_due=body.min_due,
        account_id=body.account_id,
        statement_period=body.statement_period,
        source="manual",
    )
    bill.bill_type = body.bill_type
    bill.installment_no = body.installment_no
    bill.installment_total = body.installment_total
    await db.commit()
    await db.refresh(bill)  # see the comment in patch_bill — same onupdate/expiry issue on a re-add conflict-update
    return _to_read(bill, date.today())


@router.get("/calendar", response_model=list[CalendarEventRead])
async def bills_calendar(
    person_id: PersonID,
    db: DB,
    from_date: date = Query(alias="from"),
    to_date: date = Query(alias="to"),
):
    try:
        return await occ.calendar_events(db, person_id, from_date, to_date)
    except occ.BillOccurrenceError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail)


@router.get("/{bill_id}/payment-candidates", response_model=list[PaymentCandidateRead])
async def bill_payment_candidates(
    bill_id: UUID, person_id: PersonID, db: DB, limit: int = Query(default=5, ge=1, le=20)
):
    limit = limit if isinstance(limit, int) else 5
    try:
        return await occ.payment_candidates(db, person_id, bill_id, limit)
    except occ.BillOccurrenceError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail)


@router.post("/{bill_id}/confirm-payment", response_model=BillRead)
async def confirm_bill_payment(
    bill_id: UUID, body: ConfirmBillPaymentRequest, person_id: PersonID, db: DB
):
    try:
        bill = await occ.confirm_bill_payment(db, person_id, bill_id, body.txn_id)
    except occ.BillOccurrenceError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail)
    return _to_read(bill, date.today())


@router.post("/{bill_id}/reject-payment")
async def reject_bill_payment(
    bill_id: UUID, body: RejectBillPaymentRequest, person_id: PersonID, db: DB
):
    try:
        await occ.reject_bill_payment(db, person_id, bill_id, body.txn_id)
    except occ.BillOccurrenceError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail)
    return {"ok": True}


@router.get("/{bill_id}/price-history", response_model=list[PriceHistoryEntry])
async def bill_price_history(bill_id: UUID, person_id: PersonID, db: DB):
    try:
        return await occ.price_history(db, person_id, bill_id)
    except occ.BillOccurrenceError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail)


@router.patch("/{bill_id}", response_model=BillRead)
async def patch_bill(bill_id: UUID, body: BillPatch, person_id: PersonID, db: DB):
    fields = body.model_fields_set
    if not fields:
        raise HTTPException(status_code=400, detail="Provide a field to update")

    bill = None
    if body.status is not None:
        if body.status == "paid":
            bill = await repo.mark_paid(db, person_id, bill_id)
        elif body.status == "dismissed":
            bill = await repo.dismiss(db, person_id, bill_id)
        elif body.status == "open":
            bill = await repo.reopen(db, person_id, bill_id)
        elif body.status == "skipped":
            bill = await repo.mark_skipped(db, person_id, bill_id)
        else:
            raise HTTPException(
                status_code=400, detail="status must be 'paid', 'dismissed', 'open', or 'skipped'"
            )
        if bill is None:
            raise HTTPException(status_code=404, detail="Bill not found")

    if fields - {"status"}:
        if bill is None:
            from sqlalchemy import select
            from api.models.bills import Bill
            res = await db.execute(
                select(Bill).where(Bill.id == bill_id, Bill.person_id == person_id)
            )
            bill = res.scalar_one_or_none()
        if bill is None:
            raise HTTPException(status_code=404, detail="Bill not found")
        if "kind" in fields and body.kind is not None:
            bill.kind = body.kind
        if "category" in fields and body.category is not None:
            bill.category = body.category
        if "bill_type" in fields and body.bill_type is not None:
            bill.bill_type = body.bill_type
        if "snoozed_until" in fields:
            bill.snoozed_until = body.snoozed_until
        if "installment_no" in fields:
            bill.installment_no = body.installment_no
        if "installment_total" in fields:
            bill.installment_total = body.installment_total

    await db.commit()
    # updated_at has onupdate=func.now() — its server-computed value gets
    # marked expired by the UPDATE this just committed, and a plain sync
    # attribute read on an expired async-ORM attribute crashes with
    # MissingGreenlet outside an explicit refresh (found live: every real
    # "Mark Paid"/"Dismiss" click 500'd, since no existing test exercised
    # this route through the actual HTTP layer — only the repo functions
    # directly, which never call _to_read()).
    await db.refresh(bill)
    return _to_read(bill, date.today())
