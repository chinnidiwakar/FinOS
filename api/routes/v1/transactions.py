import csv
import io
from datetime import date
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import and_, func, select

from api.core.deps import DB, PersonID
from api.models.holdings import Holding
from api.models.transactions import Transaction, TxnType
from api.schemas.transactions import CategoryUpdate, NoteUpdate, PaginatedTransactions, TransactionRead, resolve_txn_type

router = APIRouter()

# A positive cc_payment is the card-side acknowledgment that a bill was paid —
# not a real transaction on its own (the actual money movement is the matching
# debit on the paying account, which stays visible). Showing both made the
# ledger read as if money arrived twice. The underlying row is untouched (the
# card's balance still derives from it elsewhere) — this only hides it here.
_HIDE_CC_PAYMENT_ACK = and_(Transaction.txn_type == TxnType.cc_payment, Transaction.amount > 0)


@router.get("", response_model=PaginatedTransactions)
async def get_transactions(
    db: DB,
    person_id: PersonID,
    txn_id: UUID | None = Query(default=None),
    account_id: UUID | None = Query(default=None),
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    search: str | None = Query(default=None),
    categories: list[str] | None = Query(default=None),
    needs_review: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
):
    # Ledger view — show all transaction types. txn_type exclusions apply only in
    # spend analytics (/spend/* endpoints), not here. The one exception is the
    # cc_payment "received" acknowledgment leg — see _HIDE_CC_PAYMENT_ACK.
    base = (
        select(Transaction)
        .where(Transaction.person_id == person_id)
        .where(~_HIDE_CC_PAYMENT_ACK)
    )
    if txn_id:
        base = base.where(Transaction.id == txn_id)
    if account_id:
        base = base.where(Transaction.account_id == account_id)
    if from_date:
        base = base.where(Transaction.txn_date >= from_date)
    if to_date:
        base = base.where(Transaction.txn_date <= to_date)
    if search:
        base = base.where(Transaction.description_raw.ilike(f"%{search}%"))
    if categories:
        base = base.where(func.coalesce(Transaction.user_category, Transaction.category).in_(categories))
    if needs_review:
        base = base.where(Transaction.needs_review.is_(True))

    count_result = await db.execute(select(func.count()).select_from(base.subquery()))
    total = count_result.scalar_one()

    items_result = await db.execute(
        base.order_by(
            Transaction.txn_date.desc(),
            Transaction.txn_time.desc().nullslast(),
            Transaction.created_at.desc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return PaginatedTransactions(
        items=list(items_result.scalars()),
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/export")
async def export_csv(
    db: DB,
    person_id: PersonID,
    txn_id: UUID | None = Query(default=None),
    account_id: UUID | None = Query(default=None),
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    search: str | None = Query(default=None),
    needs_review: bool = Query(default=False),
):
    """Download all matching transactions as a CSV file — must match the same
    filters as GET /transactions (the ledger view) so an export never disagrees
    with what the user is looking at (e.g. a cc_payment "received" ack row
    reappearing as if money arrived twice)."""
    q = (
        select(Transaction, Holding.nickname.label("account_name"))
        .join(Holding, Holding.id == Transaction.account_id)
        .where(Transaction.person_id == person_id)
        .where(~_HIDE_CC_PAYMENT_ACK)
    )
    if txn_id:
        base = base.where(Transaction.id == txn_id)
    if account_id:
        q = q.where(Transaction.account_id == account_id)
    if from_date:
        q = q.where(Transaction.txn_date >= from_date)
    if to_date:
        q = q.where(Transaction.txn_date <= to_date)
    if search:
        q = q.where(Transaction.description_raw.ilike(f"%{search}%"))
    if needs_review:
        q = q.where(Transaction.needs_review.is_(True))
    q = q.order_by(Transaction.txn_date.desc())

    rows = (await db.execute(q)).all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "Date", "Account", "Description", "Category", "User Category",
        "Amount", "Type", "Reference Hash",
    ])
    for txn, account_name in rows:
        writer.writerow([
            txn.txn_date,
            account_name,
            txn.description_raw,
            txn.category or "",
            txn.user_category or "",
            txn.amount,
            txn.txn_type.value,
            txn.source_row_hash[:12],
        ])

    buf.seek(0)
    filename = f"finos_transactions_{from_date or 'all'}_{to_date or 'all'}.csv"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.patch("/{txn_id}/category", response_model=TransactionRead)
async def update_category(txn_id: UUID, body: CategoryUpdate, db: DB, person_id: PersonID):
    result = await db.execute(
        select(Transaction).where(Transaction.id == txn_id, Transaction.person_id == person_id)
    )
    txn = result.scalar_one_or_none()
    if txn is None:
        raise HTTPException(status_code=404, detail="Transaction not found")
    txn.user_category = body.user_category
    txn.needs_review = False  # user has confirmed — clear the flag
    # Re-derive txn_type from the (now user-set) effective category. Resets a
    # stale Transfer/CC/Investment type back to standard when the user moves a
    # txn to a real spend category, so it stops being excluded from analytics.
    txn.txn_type = resolve_txn_type(body.user_category, txn.txn_type)
    await db.commit()
    await db.refresh(txn)
    return txn


@router.patch("/{txn_id}/notes", response_model=TransactionRead)
async def update_notes(txn_id: UUID, body: NoteUpdate, db: DB, person_id: PersonID):
    result = await db.execute(
        select(Transaction).where(Transaction.id == txn_id, Transaction.person_id == person_id)
    )
    txn = result.scalar_one_or_none()
    if txn is None:
        raise HTTPException(status_code=404, detail="Transaction not found")
    txn.notes = body.notes
    await db.commit()
    await db.refresh(txn)
    return txn


