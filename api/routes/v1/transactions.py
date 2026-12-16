import csv
import hashlib
import io
import uuid
from datetime import date
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import and_, func, select

from api.core.deps import DB, PersonID
from api.models.holdings import Holding
from api.models.transactions import NATURE_CATEGORY_LABELS, Transaction, TxnType, VALID_NATURES, MoneyNature
from api.repos.holdings import adjust_wallet_balance, get_holding
from api.schemas.transactions import (
    CategoryUpdate, NatureUpdate, NoteUpdate, PaginatedTransactions,
    TransactionCreate, TransactionRead, resolve_txn_type,
)
from api.services.counterparty import find_or_create_counterparty

router = APIRouter()

# A positive cc_payment is the card-side acknowledgment that a bill was paid —
# not a real transaction on its own (the actual money movement is the matching
# debit on the paying account, which stays visible). Showing both made the
# ledger read as if money arrived twice. The underlying row is untouched (the
# card's balance still derives from it elsewhere) — this only hides it here.
_HIDE_CC_PAYMENT_ACK = and_(Transaction.txn_type == TxnType.cc_payment, Transaction.amount > 0)

# CSV formula injection guard. Descriptions come from bank/SMS text, so a
# merchant name like "=HYPERLINK(...)" (or a leading +, -, @, tab, CR) would be
# evaluated as a formula when the export is opened in Excel/Sheets. Prefixing a
# single quote neutralises it while keeping the visible text intact. Numbers
# are exempt so amounts stay numeric in the sheet.
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_cell(value) -> object:
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


def _like_contains(term: str):
    """Case-insensitive "contains" that treats %, _ and \\ in the user's search
    as literal characters. Without this, searching "50%" matched every row and
    "_" matched any single character — a silent wrong-results bug."""
    escaped = term.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
    return Transaction.description_raw.ilike(f"%{escaped}%", escape="\\")

# Labels update_nature writes into user_category — tracked so clearing the nature
# can remove the label it added without clobbering a real user-chosen category.
_NATURE_LABELS = frozenset(v for v in NATURE_CATEGORY_LABELS.values())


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
    if isinstance(txn_id, UUID):
        base = base.where(Transaction.id == txn_id)
    if account_id:
        base = base.where(Transaction.account_id == account_id)
    if from_date:
        base = base.where(Transaction.txn_date >= from_date)
    if to_date:
        base = base.where(Transaction.txn_date <= to_date)
    if search:
        base = base.where(_like_contains(search))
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
    if isinstance(txn_id, UUID):
        q = q.where(Transaction.id == txn_id)
    if account_id:
        q = q.where(Transaction.account_id == account_id)
    if from_date:
        q = q.where(Transaction.txn_date >= from_date)
    if to_date:
        q = q.where(Transaction.txn_date <= to_date)
    if search:
        q = q.where(_like_contains(search))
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
            _csv_cell(account_name),
            _csv_cell(txn.description_raw),
            _csv_cell(txn.category or ""),
            _csv_cell(txn.user_category or ""),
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
    # Assigning a real category means "this is my money" — drop any "not my money"
    # tagging so the row counts as spend/income again (mirrors the UI picker).
    txn.nature = None
    txn.counterparty_id = None
    # Re-derive txn_type from the (now user-set) effective category. Resets a
    # stale Transfer/CC/Investment type back to standard when the user moves a
    # txn to a real spend category, so it stops being excluded from analytics.
    txn.txn_type = resolve_txn_type(body.user_category, txn.txn_type)
    await db.commit()
    await db.refresh(txn)
    return txn


@router.patch("/{txn_id}/nature", response_model=TransactionRead)
async def update_nature(txn_id: UUID, body: NatureUpdate, db: DB, person_id: PersonID):
    """Tag/untag a transaction as "not my money" (a counterparty flow).

    Setting a nature drops the row out of income/expense analytics and moves its
    amount into the counterparty's derived balance / your adjusted net worth, so a
    friend's card spend + payback, or a deposit you're only holding, never shows up
    as your income or expense. Clearing the nature restores normal classification.
    """
    result = await db.execute(
        select(Transaction).where(Transaction.id == txn_id, Transaction.person_id == person_id)
    )
    txn = result.scalar_one_or_none()
    if txn is None:
        raise HTTPException(status_code=404, detail="Transaction not found")

    if body.nature is None:
        txn.nature = None
        txn.counterparty_id = None
        # Drop the auto-applied nature label so a restored row doesn't keep
        # showing "Held for Others"/"Reimbursement" as its category.
        if txn.user_category in _NATURE_LABELS:
            txn.user_category = None
        txn.txn_type = resolve_txn_type(txn.user_category or txn.category, txn.txn_type)
    else:
        if body.nature not in VALID_NATURES:
            raise HTTPException(
                status_code=422,
                detail=f"nature must be one of {sorted(VALID_NATURES)}",
            )
        try:
            cp = await find_or_create_counterparty(
                db, person_id,
                counterparty_id=body.counterparty_id,
                name=body.counterparty_name,
            )
        except ValueError as e:
            raise HTTPException(status_code=404 if "not found" in str(e) else 422, detail=str(e))
        txn.nature = body.nature
        txn.counterparty_id = cp.id if cp else None
        # A counterparty flow is never spend/income; force standard so analytics
        # exclude it even if ingest had guessed transfer/cc_payment/investment.
        txn.txn_type = TxnType.standard
        txn.needs_review = False
        if not (txn.user_category or txn.category):
            txn.user_category = NATURE_CATEGORY_LABELS[MoneyNature(body.nature)]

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


@router.post("", response_model=TransactionRead, status_code=201)
async def create_manual_transaction(body: TransactionCreate, db: DB, person_id: PersonID):
    """Create a manual transaction (e.g. Cash, UPI Lite, or wallet top-up transfer)."""
    holding = await get_holding(db, body.account_id, person_id)
    if holding is None:
        raise HTTPException(status_code=404, detail="Account not found")

    counter_holding: Holding | None = None
    if body.counter_account_id is not None:
        if body.counter_account_id == body.account_id:
            raise HTTPException(status_code=422, detail="Source and destination accounts must differ")
        counter_holding = await get_holding(db, body.counter_account_id, person_id)
        if counter_holding is None:
            raise HTTPException(status_code=404, detail="Destination account not found")

    signed = -body.amount if body.direction == "debit" else body.amount
    eff_type = TxnType.transfer if counter_holding is not None else resolve_txn_type(body.category, body.txn_type)
    eff_category = body.category or ("Transfer" if eff_type == TxnType.transfer else None)

    txn = Transaction(
        person_id=person_id,
        account_id=holding.id,
        txn_date=body.txn_date,
        amount=signed,
        txn_type=eff_type,
        description_raw=body.description.strip(),
        merchant_clean=body.merchant.strip() if body.merchant else None,
        user_category=eff_category,
        notes=body.notes,
        source_row_hash=hashlib.sha256(f"manual|{uuid.uuid4()}".encode()).hexdigest(),
        source="manual",
        confidence="manual",
        is_pending=False,
        observation_count=1,
        needs_review=False,
    )
    db.add(txn)

    if counter_holding is not None:
        counter_txn = Transaction(
            person_id=person_id,
            account_id=counter_holding.id,
            txn_date=body.txn_date,
            amount=-signed,
            txn_type=TxnType.transfer,
            description_raw=f"{body.description.strip()} ({holding.nickname} → {counter_holding.nickname})",
            merchant_clean=body.merchant.strip() if body.merchant else None,
            user_category="Transfer",
            notes=body.notes,
            source_row_hash=hashlib.sha256(f"manual|{uuid.uuid4()}".encode()).hexdigest(),
            source="manual",
            confidence="manual",
            is_pending=False,
            observation_count=1,
            needs_review=False,
        )
        db.add(counter_txn)

    await db.commit()

    await adjust_wallet_balance(db, holding, signed, body.txn_date)
    if counter_holding is not None:
        await adjust_wallet_balance(db, counter_holding, -signed, body.txn_date)

    await db.refresh(txn)
    return txn


@router.delete("/{txn_id}")
async def delete_manual_transaction(txn_id: UUID, db: DB, person_id: PersonID):
    """Delete a manually entered transaction (never deletes bank-synced rows)."""
    result = await db.execute(
        select(Transaction).where(Transaction.id == txn_id, Transaction.person_id == person_id)
    )
    txn = result.scalar_one_or_none()
    if txn is None:
        raise HTTPException(status_code=404, detail="Transaction not found")
    if txn.source != "manual":
        raise HTTPException(status_code=400, detail="Only manually added transactions can be deleted")

    holding = await get_holding(db, txn.account_id, person_id)
    delta = -txn.amount
    txn_date = txn.txn_date
    await db.delete(txn)
    await db.commit()

    if holding is not None:
        await adjust_wallet_balance(db, holding, delta, txn_date)
    return {"deleted": True}


