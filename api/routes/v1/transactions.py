import csv
import hashlib
import io
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel as _BaseModel
from sqlalchemy import and_, delete as sa_delete, func, or_, select, update as sa_update

from api.core.database import AsyncSessionLocal
from api.core.deps import DB, PersonID
from api.models.bills import Bill
from api.models.holdings import Holding, HoldingFlow
from api.models.transactions import NATURE_CATEGORY_LABELS, Transaction, TransactionSplit, TxnType, VALID_NATURES, MoneyNature
from api.repos.holdings import adjust_wallet_balance, get_holding
from api.schemas.transactions import (
    BulkDeleteRequest, BulkUpdateRequest, CategoryUpdate, LinkTransferRequest,
    UnlinkTransferRequest,
    NatureUpdate, NoteUpdate, PaginatedTransactions, TagBrief,
    ReconciledUpdate, RecurringLinkRequest,
    TransactionCreate, TransactionRead, TransactionUpdate, resolve_txn_type,
)
from api.services.counterparty import find_or_create_counterparty
from api.services.merchant_matching import match_new_transactions
from api.services.transfer_matching import TransferMatchError, apply_transfer_pair

router = APIRouter()


async def _txn_reads(db: DB, txns: list[Transaction]) -> list[TransactionRead]:
    """Serialise transactions with their tags in one batched query (no N+1)."""
    reads = [TransactionRead.model_validate(t) for t in txns]
    if not reads:
        return reads
    from api.models.planning import Tag, TransactionTag

    rows = (
        await db.execute(
            select(TransactionTag.transaction_id, Tag)
            .join(Tag, Tag.id == TransactionTag.tag_id)
            .where(TransactionTag.transaction_id.in_([t.id for t in txns]))
            .order_by(Tag.name.asc())
        )
    ).all()
    by_txn: dict[UUID, list[TagBrief]] = {}
    for tid, tag in rows:
        by_txn.setdefault(tid, []).append(TagBrief.model_validate(tag))
    for r in reads:
        r.tags = by_txn.get(r.id, [])
    return reads


async def _txn_read(db: DB, txn: Transaction) -> TransactionRead:
    return (await _txn_reads(db, [txn]))[0]

# A positive cc_payment is the card-side acknowledgment that a bill was paid —
# not a real transaction on its own (the actual money movement is the matching
# debit on the paying account, which stays visible). Showing both made the
# ledger read as if money arrived twice. The underlying row is untouched (the
# card's balance still derives from it elsewhere) — this only hides it here.
_HIDE_CC_PAYMENT_ACK = and_(Transaction.txn_type == TxnType.cc_payment, Transaction.amount > 0)

# Match spend.py's definition so "N transactions need review" and the Review
# link (/transactions?needs_review=true) never diverge.
_NEEDS_REVIEW = or_(
    Transaction.needs_review.is_(True),
    and_(Transaction.category.is_(None), Transaction.user_category.is_(None)),
)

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
    pattern = f"%{escaped}%"
    return or_(
        Transaction.description_raw.ilike(pattern, escape="\\"),
        Transaction.merchant_clean.ilike(pattern, escape="\\"),
        Transaction.notes.ilike(pattern, escape="\\"),
    )


def _as_uuid(value):
    return value if isinstance(value, UUID) else None


def _lock_fields(txn: Transaction, *fields: str) -> None:
    locked = list(txn.locked_fields or [])
    for f in fields:
        if f and f not in locked:
            locked.append(f)
    txn.locked_fields = locked


def _as_str(value):
    return value if isinstance(value, str) and value else None


def _as_decimal(value):
    return value if isinstance(value, Decimal) else None


def _as_date(value):
    return value if isinstance(value, date) else None


def _apply_ledger_filters(
    query,
    *,
    person_id,
    txn_id=None,
    account_id=None,
    from_date=None,
    to_date=None,
    search=None,
    categories=None,
    tag_id=None,
    needs_review=False,
    txn_type=None,
    amount_min=None,
    amount_max=None,
    merchant=None,
    reconciled=None,
):
    query = query.where(Transaction.person_id == person_id).where(~_HIDE_CC_PAYMENT_ACK)
    txn_id = _as_uuid(txn_id)
    account_id = _as_uuid(account_id)
    tag_id = _as_uuid(tag_id)
    from_date = _as_date(from_date)
    to_date = _as_date(to_date)
    search = _as_str(search)
    merchant = _as_str(merchant)
    txn_type = _as_str(txn_type)
    amount_min = _as_decimal(amount_min)
    amount_max = _as_decimal(amount_max)
    if txn_id:
        query = query.where(Transaction.id == txn_id)
    if account_id:
        query = query.where(Transaction.account_id == account_id)
    if from_date:
        query = query.where(Transaction.txn_date >= from_date)
    if to_date:
        query = query.where(Transaction.txn_date <= to_date)
    if search:
        query = query.where(_like_contains(search))
    if isinstance(categories, (list, tuple)) and categories:
        query = query.where(func.coalesce(Transaction.user_category, Transaction.category).in_(categories))
    if tag_id:
        from api.models.planning import TransactionTag
        query = query.where(
            Transaction.id.in_(
                select(TransactionTag.transaction_id).where(TransactionTag.tag_id == tag_id)
            )
        )
    if needs_review is True:
        query = query.where(_NEEDS_REVIEW)
    if txn_type:
        query = query.where(Transaction.txn_type == txn_type)
    if amount_min is not None:
        query = query.where(func.abs(Transaction.amount) >= amount_min)
    if amount_max is not None:
        query = query.where(func.abs(Transaction.amount) <= amount_max)
    if merchant:
        escaped = merchant.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
        query = query.where(Transaction.merchant_clean.ilike(f"%{escaped}%", escape="\\"))
    if reconciled is True:
        query = query.where(Transaction.reconciled_at.isnot(None))
    elif reconciled is False:
        query = query.where(Transaction.reconciled_at.is_(None))
    return query

# Labels update_nature writes into user_category — tracked so clearing the nature
# can remove the label it added without clobbering a real user-chosen category.
_NATURE_LABELS = frozenset(v for v in NATURE_CATEGORY_LABELS.values())

_MANUAL_XFER_PREFIX = "manual_xfer:"
_TRANSFER_CATEGORY = "Transfer"


def manual_single_hash(account_id, txn_date, signed_amount, description: str) -> str:
    """Deterministic idempotency hash for a plain (non-transfer) manual entry."""
    return hashlib.sha256(
        f"manual|{account_id}|{txn_date}|{signed_amount}|{(description or '').strip()}".encode()
    ).hexdigest()


def manual_transfer_leg_hash(txn_ref: str, account_id) -> str:
    """Deterministic per-leg hash for a paired manual transfer leg.

    Accepts either the full ``manual_xfer:<uuid>`` ref or just the uuid part;
    the digest is always ``sha256("manual_xfer:<ref>|<account_id>")``.
    """
    ref = str(txn_ref or "")
    if ref.startswith(_MANUAL_XFER_PREFIX):
        ref = ref[len(_MANUAL_XFER_PREFIX):]
    return hashlib.sha256(
        f"manual_xfer:{ref}|{account_id}".encode()
    ).hexdigest()


def build_transfer_description(base: str, source_nickname: str, dest_nickname: str) -> str:
    """Sibling-leg description showing where the money moved from/to."""
    return f"{(base or '').strip()} ({source_nickname} → {dest_nickname})"


def strip_transfer_description_suffix(
    description: str, source_nickname: str, dest_nickname: str
) -> str:
    """Recover the plain base description from a sibling leg's decorated text."""
    suffix = f" ({source_nickname} → {dest_nickname})"
    if description.endswith(suffix):
        return description[: -len(suffix)]
    return description


def _is_paired_transfer(txn: Transaction) -> bool:
    return bool(txn.txn_ref and txn.txn_ref.startswith(_MANUAL_XFER_PREFIX))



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
    tag_id: UUID | None = Query(default=None),
    needs_review: bool = Query(default=False),
    txn_type: str | None = Query(default=None),
    amount_min: Decimal | None = Query(default=None),
    amount_max: Decimal | None = Query(default=None),
    merchant: str | None = Query(default=None),
    reconciled: bool | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
):
    # Ledger view — show all transaction types. txn_type exclusions apply only in
    # spend analytics (/spend/* endpoints), not here. The one exception is the
    # cc_payment "received" acknowledgment leg — see _HIDE_CC_PAYMENT_ACK.
    base = _apply_ledger_filters(
        select(Transaction),
        person_id=person_id,
        txn_id=txn_id,
        account_id=account_id,
        from_date=from_date,
        to_date=to_date,
        search=search,
        categories=categories,
        tag_id=tag_id,
        needs_review=needs_review,
        txn_type=txn_type,
        amount_min=amount_min,
        amount_max=amount_max,
        merchant=merchant,
        reconciled=reconciled,
    )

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
    txns = list(items_result.scalars())
    return PaginatedTransactions(
        items=await _txn_reads(db, txns),
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/name-suggestions")
async def name_suggestions(
    db: DB,
    person_id: PersonID,
    q: str = Query(default="", max_length=80),
    account_id: UUID | None = Query(default=None),
):
    """Merchant/name autocomplete from the catalog + historical clean merchants."""
    from api.models.transactions import Merchant
    needle = q.strip()
    suggestions: list[str] = []
    seen: set[str] = set()

    def add(value: str | None) -> None:
        if not value:
            return
        v = value.strip()
        if not v:
            return
        key = v.lower()
        if key in seen:
            return
        if needle and needle.lower() not in key:
            return
        seen.add(key)
        suggestions.append(v)

    if needle:
        merchants = (await db.execute(select(Merchant))).scalars().all()
        for m in merchants:
            add(m.canonical_name)
            for alias in (m.aliases or []):
                add(alias)
        txn_q = select(Transaction.merchant_clean).where(
            Transaction.person_id == person_id,
            Transaction.merchant_clean.isnot(None),
        )
        if account_id is not None:
            txn_q = txn_q.where(Transaction.account_id == account_id)
        esc = needle.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
        txn_q = txn_q.where(Transaction.merchant_clean.ilike(f"%{esc}%", escape="\\")).distinct().limit(40)
        for (mc,) in (await db.execute(txn_q)).all():
            add(mc)
        suggestions.sort(key=lambda s: (not s.lower().startswith(needle.lower()), len(s), s.lower()))
        return suggestions[:10]

    # Empty query — return recent distinct clean merchants for this account/person.
    txn_q = select(Transaction.merchant_clean).where(
        Transaction.person_id == person_id,
        Transaction.merchant_clean.isnot(None),
    )
    if account_id is not None:
        txn_q = txn_q.where(Transaction.account_id == account_id)
    txn_q = txn_q.order_by(Transaction.txn_date.desc()).limit(40)
    for (mc,) in (await db.execute(txn_q)).all():
        add(mc)
    return suggestions[:10]


@router.post("/{txn_id}/recurring", response_model=TransactionRead)
async def mark_transaction_recurring(
    txn_id: UUID, body: RecurringLinkRequest, db: DB, person_id: PersonID
):
    """Manually mark a transaction as recurring (creates/links its RecurringSeries)."""
    from api.models.recurring import RecurringSeries
    from api.repos.recurring import upsert_series
    from api.services.recurring import series_key

    txn = (await db.execute(
        select(Transaction).where(Transaction.id == txn_id, Transaction.person_id == person_id)
    )).scalar_one_or_none()
    if txn is None:
        raise HTTPException(status_code=404, detail="Transaction not found")
    sk = series_key(txn.description_raw, txn.merchant_clean)
    if sk is None:
        label = (txn.merchant_clean or txn.description_raw or "Manual recurring").strip()[:60]
        kind, key, label = "OTHER", label.lower(), label
    else:
        kind, key, label = sk
    direction = "income" if txn.amount > 0 else "expense"
    existing = (await db.execute(
        select(RecurringSeries).where(
            RecurringSeries.person_id == person_id,
            RecurringSeries.direction == direction,
            RecurringSeries.merchant_key == key,
        )
    )).scalar_one_or_none()
    gap_days = {"monthly": 30, "quarterly": 91, "annual": 365}.get(body.cadence)
    next_expected = txn.txn_date + timedelta(days=gap_days) if gap_days else None
    if existing is None:
        series = await upsert_series(
            db,
            person_id=person_id,
            merchant_key=key,
            merchant_label=label,
            direction=direction,
            kind=kind,
            cadence=body.cadence,
            confidence="high",
            status="confirmed",
            typical_amount=abs(Decimal(txn.amount)),
            amount_varies=False,
            occurrences=1,
            months_seen=1,
            median_gap_days=gap_days,
            first_seen=txn.txn_date,
            last_seen=txn.txn_date,
            next_expected=next_expected,
            expected_amount=abs(Decimal(txn.amount)),
            variable_amount=False,
            source_account_id=txn.account_id,
        )
    else:
        series = existing
    txn.recurring_series_id = series.id
    _lock_fields(txn, "recurring_series_id")
    await db.commit()
    await db.refresh(txn)
    return await _txn_read(db, txn)


@router.delete("/{txn_id}/recurring", response_model=TransactionRead)
async def unmark_transaction_recurring(txn_id: UUID, db: DB, person_id: PersonID):
    txn = (await db.execute(
        select(Transaction).where(Transaction.id == txn_id, Transaction.person_id == person_id)
    )).scalar_one_or_none()
    if txn is None:
        raise HTTPException(status_code=404, detail="Transaction not found")
    txn.recurring_series_id = None
    await db.commit()
    await db.refresh(txn)
    return await _txn_read(db, txn)


@router.patch("/{txn_id}/reconciled", response_model=TransactionRead)
async def update_reconciled(txn_id: UUID, body: ReconciledUpdate, db: DB, person_id: PersonID):
    txn = (await db.execute(
        select(Transaction).where(Transaction.id == txn_id, Transaction.person_id == person_id)
    )).scalar_one_or_none()
    if txn is None:
        raise HTTPException(status_code=404, detail="Transaction not found")
    txn.reconciled_at = datetime.now(timezone.utc) if body.reconciled else None
    await db.commit()
    await db.refresh(txn)
    return await _txn_read(db, txn)


# ── Duplicate Merge Review Queue ──────────────────────────────────────────────

class DuplicatePairRead(_BaseModel):
    id: str
    keep: TransactionRead
    drop: TransactionRead
    confidence: str
    reason: str
    amount_diff: Decimal
    date_diff_days: int


class MergeTransactionRequest(_BaseModel):
    drop_id: UUID


class DismissDuplicateRequest(_BaseModel):
    txn_a_id: UUID
    txn_b_id: UUID


@router.get("/duplicates", response_model=list[DuplicatePairRead])
async def get_duplicate_candidates(
    db: DB,
    person_id: PersonID,
    limit: int = Query(default=50, ge=1, le=200),
):
    from api.services.duplicate_review import find_duplicate_candidates

    pairs = await find_duplicate_candidates(db, person_id, limit=limit)
    return [DuplicatePairRead(**p) for p in pairs]


@router.post("/duplicates/dismiss")
async def dismiss_duplicate(body: DismissDuplicateRequest, db: DB, person_id: PersonID):
    from api.services.duplicate_review import dismiss_duplicate_pair

    await dismiss_duplicate_pair(db, person_id, body.txn_a_id, body.txn_b_id)
    return {"ok": True}


@router.post("/{keep_id}/merge", response_model=TransactionRead)
async def merge_duplicate(keep_id: UUID, body: MergeTransactionRequest, db: DB, person_id: PersonID):
    from api.services.duplicate_review import merge_transactions

    merged = await merge_transactions(db, person_id, keep_id, body.drop_id)
    return await _txn_read(db, merged)


@router.get("/export")
async def export_csv(
    db: DB,
    person_id: PersonID,
    txn_id: UUID | None = Query(default=None),
    account_id: UUID | None = Query(default=None),
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    search: str | None = Query(default=None),
    categories: list[str] | None = Query(default=None),
    tag_id: UUID | None = Query(default=None),
    needs_review: bool = Query(default=False),
    txn_type: str | None = Query(default=None),
    amount_min: Decimal | None = Query(default=None),
    amount_max: Decimal | None = Query(default=None),
    merchant: str | None = Query(default=None),
    reconciled: bool | None = Query(default=None),
):
    """Download all matching transactions as a CSV file — must match the same
    filters as GET /transactions (the ledger view) so an export never disagrees
    with what the user is looking at (e.g. a cc_payment "received" ack row
    reappearing as if money arrived twice)."""
    q = _apply_ledger_filters(
        select(Transaction, Holding.nickname.label("account_name")).join(
            Holding, Holding.id == Transaction.account_id
        ),
        person_id=person_id,
        txn_id=txn_id,
        account_id=account_id,
        from_date=from_date,
        to_date=to_date,
        search=search,
        categories=categories if isinstance(categories, (list, tuple)) else None,
        tag_id=tag_id,
        needs_review=needs_review,
        txn_type=txn_type,
        amount_min=amount_min,
        amount_max=amount_max,
        merchant=merchant,
        reconciled=reconciled,
    )
    q = q.order_by(Transaction.txn_date.desc())

    async def csv_rows():
        # FastAPI 0.115 closes dependency sessions before the response streams.
        async with AsyncSessionLocal() as session:
            result = await session.stream(q.execution_options(yield_per=500))
            try:
                buf = io.StringIO()
                writer = csv.writer(buf)
                writer.writerow([
                    "Date", "Account", "Description", "Category", "User Category",
                    "Amount", "Type", "Reference Hash",
                    "Notes", "Tags", "Nature", "FX Currency", "FX Amount",
                    "FX INR Amount", "Fee Amount", "Reconciled",
                ])
                yield buf.getvalue()
                async for batch in result.partitions(500):
                    txn_ids = [txn.id for txn, _ in batch]
                    tags_by_txn: dict = {}
                    if txn_ids:
                        from api.models.planning import Tag, TransactionTag
                        tag_rows = (await session.execute(
                            select(TransactionTag.transaction_id, Tag.name)
                            .join(Tag, Tag.id == TransactionTag.tag_id)
                            .where(TransactionTag.transaction_id.in_(txn_ids))
                            .order_by(Tag.name.asc())
                        )).all()
                        for tid, tname in tag_rows:
                            tags_by_txn.setdefault(tid, []).append(tname)
                    for txn, account_name in batch:
                        buf.seek(0)
                        buf.truncate(0)
                        writer.writerow([
                            txn.txn_date,
                            _csv_cell(account_name),
                            _csv_cell(txn.description_raw),
                            _csv_cell(txn.category or ""),
                            _csv_cell(txn.user_category or ""),
                            txn.amount,
                            txn.txn_type.value,
                            txn.source_row_hash[:12],
                            _csv_cell(txn.notes or ""),
                            _csv_cell(",".join(tags_by_txn.get(txn.id, []))),
                            _csv_cell(txn.nature or ""),
                            _csv_cell(txn.fx_currency or ""),
                            txn.fx_amount if txn.fx_amount is not None else "",
                            txn.fx_inr_amount if txn.fx_inr_amount is not None else "",
                            txn.fee_amount if txn.fee_amount is not None else "",
                            "yes" if txn.reconciled_at else "",
                        ])
                        yield buf.getvalue()
            finally:
                await result.close()

    filename = f"finos_transactions_{from_date or 'all'}_{to_date or 'all'}.csv"
    return StreamingResponse(
        csv_rows(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/bulk")
async def bulk_update_transactions(body: BulkUpdateRequest, db: DB, person_id: PersonID):
    result = await db.execute(
        select(Transaction).where(Transaction.person_id == person_id, Transaction.id.in_(body.ids))
    )
    rows = list(result.scalars())
    if len(rows) != len(set(body.ids)):
        raise HTTPException(status_code=404, detail="One or more transactions were not found")
    from api.models.planning import Tag, TransactionTag
    valid_tags = []
    if body.tag_ids:
        valid_tags = list((
            await db.execute(select(Tag).where(Tag.person_id == person_id, Tag.id.in_(body.tag_ids)))
        ).scalars())
    now = datetime.now(timezone.utc)
    fields_set = body.model_fields_set
    tag_ids = body.tag_ids
    for txn in rows:
        if body.user_category is not None:
            txn.user_category = body.user_category
            txn.needs_review = False
            txn.nature = None
            txn.counterparty_id = None
            txn.txn_type = resolve_txn_type(body.user_category, txn.txn_type)
            _lock_fields(txn, "user_category")
        if "notes" in fields_set and (body.notes is None or body.notes is not None):
            txn.notes = body.notes
            _lock_fields(txn, "notes")
        if "merchant" in fields_set:
            label = (body.merchant or "").strip()
            txn.merchant_clean = label or None
            txn.merchant_id = None
            _lock_fields(txn, "merchant_clean")
        if body.reconciled is not None:
            txn.reconciled_at = now if body.reconciled else None
        if tag_ids is not None:
            if body.tag_op == "replace":
                await db.execute(sa_delete(TransactionTag).where(TransactionTag.transaction_id == txn.id))
                for tag in valid_tags:
                    db.add(TransactionTag(transaction_id=txn.id, tag_id=tag.id))
            elif body.tag_op == "add":
                existing = set((await db.execute(
                    select(TransactionTag.tag_id).where(TransactionTag.transaction_id == txn.id)
                )).scalars().all())
                for tag in valid_tags:
                    if tag.id not in existing:
                        db.add(TransactionTag(transaction_id=txn.id, tag_id=tag.id))
            elif body.tag_op == "remove":
                await db.execute(
                    sa_delete(TransactionTag).where(
                        TransactionTag.transaction_id == txn.id,
                        TransactionTag.tag_id.in_([t.id for t in valid_tags]),
                    )
                )
    if body.merchant is not None and body.merchant.strip():
        await match_new_transactions(db, person_id, rows, use_description=False)
    await db.commit()
    return {"updated": len(rows)}


@router.post("/bulk-delete")
async def bulk_delete_transactions(body: BulkDeleteRequest, db: DB, person_id: PersonID):
    result = await db.execute(
        select(Transaction).where(Transaction.person_id == person_id, Transaction.id.in_(body.ids))
    )
    rows = list(result.scalars())
    if len(rows) != len(set(body.ids)):
        raise HTTPException(status_code=404, detail="One or more transactions were not found")
    if any(txn.source != "manual" for txn in rows):
        raise HTTPException(status_code=400, detail="Only manually added transactions can be deleted")
    deleted = 0
    seen: set[UUID] = set()
    for txn in rows:
        if txn.id in seen:
            continue
        outcome = await delete_manual_transaction(txn.id, db, person_id)
        deleted += int(outcome.get("deleted", 1))
        seen.add(txn.id)
    return {"deleted": deleted}


def _already_paired(txn: Transaction) -> bool:
    return bool(txn.transfer_pair_id) or _is_paired_transfer(txn)


@router.post("/link-transfer", response_model=TransactionRead)
async def link_transfer(body: LinkTransferRequest, db: DB, person_id: PersonID):
    try:
        left, _right, _pair_id = await apply_transfer_pair(
            db,
            person_id,
            body.txn_id,
            body.counter_txn_id,
            kind="funds_movement",
            allow_tolerance=False,
        )
    except TransferMatchError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail)
    return left


@router.post("/unlink-transfer", response_model=TransactionRead)
async def unlink_transfer(body: UnlinkTransferRequest, db: DB, person_id: PersonID):
    result = await db.execute(
        select(Transaction).where(Transaction.id == body.txn_id, Transaction.person_id == person_id)
    )
    txn = result.scalar_one_or_none()
    if txn is None:
        raise HTTPException(status_code=404, detail="Transaction not found")
    if txn.transfer_pair_id is None:
        raise HTTPException(status_code=422, detail="This transaction is not a linked transfer")
    pair_id = txn.transfer_pair_id
    legs = list((
        await db.execute(
            select(Transaction).where(
                Transaction.person_id == person_id,
                Transaction.transfer_pair_id == pair_id,
            )
        )
    ).scalars())
    for leg in legs:
        leg.transfer_pair_id = None
        if leg.user_category == _TRANSFER_CATEGORY:
            leg.user_category = None
        leg.txn_type = resolve_txn_type(leg.user_category or leg.category, TxnType.standard)
        leg.needs_review = True
    await db.commit()
    await db.refresh(txn)
    return await _txn_read(db, txn)


@router.get("/{txn_id}/transfer-candidates", response_model=list[TransactionRead])
async def transfer_candidates(txn_id: UUID, db: DB, person_id: PersonID):
    result = await db.execute(
        select(Transaction).where(Transaction.id == txn_id, Transaction.person_id == person_id)
    )
    txn = result.scalar_one_or_none()
    if txn is None:
        raise HTTPException(status_code=404, detail="Transaction not found")
    if _already_paired(txn) or txn.amount == 0:
        return []
    window_start = date.fromordinal(txn.txn_date.toordinal() - 7)
    window_end = date.fromordinal(txn.txn_date.toordinal() + 7)
    opposite_positive = txn.amount < 0
    candidates = (
        await db.execute(
            select(Transaction)
            .where(
                Transaction.person_id == person_id,
                Transaction.id != txn.id,
                Transaction.account_id != txn.account_id,
                Transaction.transfer_pair_id.is_(None),
                Transaction.txn_date >= window_start,
                Transaction.txn_date <= window_end,
                func.abs(Transaction.amount) == abs(txn.amount),
                Transaction.amount > 0 if opposite_positive else Transaction.amount < 0,
            )
            .order_by(Transaction.txn_date.desc())
            .limit(20)
        )
    ).scalars().all()
    return [row for row in candidates if not _is_paired_transfer(row)]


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
    _lock_fields(txn, "user_category")
    # Assigning a real category means "this is my money" — drop any "not my money"
    # tagging so the row counts as spend/income again (mirrors the UI picker).
    txn.nature = None
    txn.counterparty_id = None
    # Re-derive txn_type from the (now user-set) effective category. Resets a
    # stale Transfer/CC/Investment type back to standard when the user moves a
    # txn to a real spend category, so it stops being excluded from analytics.
    txn.txn_type = resolve_txn_type(body.user_category, txn.txn_type)
    await db.commit()
    if txn.txn_type == TxnType.cc_payment:
        from api.services.bills import reconcile_bills
        try:
            await reconcile_bills(db, person_id)
        except Exception:
            pass
    await db.refresh(txn)
    return await _txn_read(db, txn)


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

    _lock_fields(txn, "nature", "counterparty_id")
    await db.commit()
    await db.refresh(txn)
    return await _txn_read(db, txn)


@router.patch("/{txn_id}/notes", response_model=TransactionRead)
async def update_notes(txn_id: UUID, body: NoteUpdate, db: DB, person_id: PersonID):
    result = await db.execute(
        select(Transaction).where(Transaction.id == txn_id, Transaction.person_id == person_id)
    )
    txn = result.scalar_one_or_none()
    if txn is None:
        raise HTTPException(status_code=404, detail="Transaction not found")
    txn.notes = body.notes
    _lock_fields(txn, "notes")
    await db.commit()
    await db.refresh(txn)
    return await _txn_read(db, txn)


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
    eff_category = (
        _TRANSFER_CATEGORY
        if counter_holding is not None
        else (body.category or ("Transfer" if eff_type == TxnType.transfer else None))
    )
    xfer_ref = f"{_MANUAL_XFER_PREFIX}{uuid.uuid4()}" if counter_holding is not None else None
    base_description = body.description.strip()

    # Deterministic for transfers (shared xfer_ref ties both legs to one
    # entry, one hash per leg account); for a plain entry the same
    # (account, date, amount, text) re-posted is the same row, so returning
    # the existing row makes it idempotent.
    row_hash = (
        manual_transfer_leg_hash(xfer_ref, holding.id)
        if xfer_ref
        else manual_single_hash(holding.id, body.txn_date, signed, base_description)
    )
    if not xfer_ref:
        existing_res = await db.execute(
            select(Transaction).where(
                Transaction.account_id == holding.id,
                Transaction.source_row_hash == row_hash,
            )
        )
        existing_txn = existing_res.scalar_one_or_none()
        if existing_txn is not None:
            return existing_txn

    # Descriptions follow the post-edit money direction: the source (negative)
    # leg carries the plain description, the destination leg gets the route
    # suffix. This keeps debit-created transfers identical to before while
    # fixing credit-direction transfers whose suffix named the wrong source.
    primary_desc = base_description
    counter_desc = base_description
    if counter_holding is not None:
        if signed < 0:
            source_nick, dest_nick = holding.nickname, counter_holding.nickname
        else:
            source_nick, dest_nick = counter_holding.nickname, holding.nickname
        if signed < 0:
            primary_desc = base_description
            counter_desc = build_transfer_description(base_description, source_nick, dest_nick)
        else:
            primary_desc = build_transfer_description(base_description, source_nick, dest_nick)
            counter_desc = base_description

    txn = Transaction(
        person_id=person_id,
        account_id=holding.id,
        txn_date=body.txn_date,
        amount=signed,
        txn_type=eff_type,
        description_raw=primary_desc,
        merchant_clean=body.merchant.strip() if body.merchant else None,
        user_category=eff_category,
        txn_ref=xfer_ref,
        notes=body.notes,
        source_row_hash=row_hash,
        source="manual",
        confidence="manual",
        is_pending=False,
        observation_count=1,
        needs_review=False,
        fx_currency=body.fx_currency.upper() if body.fx_currency else None,
        fx_amount=body.fx_amount,
        fx_inr_amount=body.fx_inr_amount or (body.amount if body.fx_currency else None),
        fx_rate=body.fx_rate,
        fee_amount=body.fee_amount if (signed < 0 or counter_holding is None) else None,
    )
    db.add(txn)
    created = [txn]

    if counter_holding is not None:
        counter_txn = Transaction(
            person_id=person_id,
            account_id=counter_holding.id,
            txn_date=body.txn_date,
            amount=-signed,
            txn_type=TxnType.transfer,
            description_raw=counter_desc,
            merchant_clean=body.merchant.strip() if body.merchant else None,
            user_category=_TRANSFER_CATEGORY,
            txn_ref=xfer_ref,
            notes=body.notes,
            source_row_hash=manual_transfer_leg_hash(xfer_ref, counter_holding.id),
            source="manual",
            confidence="manual",
            is_pending=False,
            observation_count=1,
            needs_review=False,
            fee_amount=body.fee_amount if signed > 0 else None,
        )
        db.add(counter_txn)
        created.append(counter_txn)

    await match_new_transactions(db, person_id, created)
    await db.commit()

    await adjust_wallet_balance(db, holding, signed, body.txn_date)
    if counter_holding is not None:
        await adjust_wallet_balance(db, counter_holding, -signed, body.txn_date)

    await db.refresh(txn)
    return await _txn_read(db, txn)


@router.patch("/{txn_id}", response_model=TransactionRead)
async def update_manual_transaction(
    txn_id: UUID, body: TransactionUpdate, db: DB, person_id: PersonID,
):
    """Edit a manually entered transaction (never edits bank-synced rows).

    Paired manual transfers (``manual_xfer:`` legs) are edited as one logical
    entry: account/type/category constraints are validated, date/amount/notes/
    merchant are mirrored to sibling legs, descriptions follow the post-edit
    debit/credit direction, and per-leg hashes are recomputed with collision
    checks.
    """
    result = await db.execute(
        select(Transaction).where(Transaction.id == txn_id, Transaction.person_id == person_id)
    )
    txn = result.scalar_one_or_none()
    if txn is None:
        raise HTTPException(status_code=404, detail="Transaction not found")
    if txn.source != "manual":
        raise HTTPException(status_code=400, detail="Only manually added transactions can be edited")

    siblings: list[Transaction] = []
    if _is_paired_transfer(txn):
        sib_res = await db.execute(
            select(Transaction).where(
                Transaction.person_id == person_id,
                Transaction.txn_ref == txn.txn_ref,
                Transaction.id != txn.id,
                Transaction.source == "manual",
            )
        )
        siblings = list(sib_res.scalars().all())
    paired = bool(siblings)
    legs = [txn, *siblings]

    # Validate paired-transfer invariants before mutating anything.
    if paired:
        if body.account_id is not None and any(s.account_id == body.account_id for s in siblings):
            raise HTTPException(
                status_code=422,
                detail="Account cannot be changed to the paired transfer leg's account",
            )
        if body.txn_type is not None and body.txn_type != TxnType.transfer:
            raise HTTPException(
                status_code=422,
                detail="Paired transfer legs must keep txn_type=transfer",
            )
        if "category" in body.model_fields_set and body.category != _TRANSFER_CATEGORY:
            raise HTTPException(
                status_code=422,
                detail="Paired transfer legs must keep category='Transfer'",
            )

    # Fetch every holding referenced before/after the edit so wallet balance
    # adjustments can run after commit (same pattern as delete).
    account_ids = {leg.account_id for leg in legs}
    if body.account_id is not None and body.account_id != txn.account_id:
        new_holding = await get_holding(db, body.account_id, person_id)
        if new_holding is None:
            raise HTTPException(status_code=404, detail="Account not found")
        account_ids.add(body.account_id)
    holdings_by_id: dict[UUID, Holding] = {}
    for aid in account_ids:
        h = await get_holding(db, aid, person_id)
        if h is not None:
            holdings_by_id[aid] = h

    old_states = [
        (leg, leg.account_id, leg.amount, leg.txn_date) for leg in legs
    ]

    # Recover the plain base description (sibling legs carry a route suffix).
    base_description = txn.description_raw
    if paired:
        old_source = next((leg for leg in legs if leg.amount < 0), None)
        old_dest = next(
            (leg for leg in legs if leg is not old_source and leg.amount > 0), None
        )
        if txn is not old_source and old_source is not None and old_dest is not None:
            src_h = holdings_by_id.get(old_source.account_id)
            dst_h = holdings_by_id.get(old_dest.account_id)
            if src_h is not None and dst_h is not None:
                base_description = strip_transfer_description_suffix(
                    txn.description_raw, src_h.nickname, dst_h.nickname
                )
    if body.description is not None:
        base_description = body.description.strip()

    # Apply field edits to the target leg.
    if body.account_id is not None and body.account_id != txn.account_id:
        txn.account_id = body.account_id
    if body.txn_date is not None:
        txn.txn_date = body.txn_date
    if body.amount is not None or body.direction is not None:
        mag = body.amount if body.amount is not None else abs(txn.amount)
        direction = body.direction or ("debit" if txn.amount < 0 else "credit")
        txn.amount = -mag if direction == "debit" else mag
    if body.description is not None and not paired:
        txn.description_raw = base_description
    if "merchant" in body.model_fields_set:
        txn.merchant_clean = body.merchant.strip() if body.merchant else None
        txn.merchant_id = None
    if "category" in body.model_fields_set:
        txn.user_category = body.category
    if "notes" in body.model_fields_set:
        txn.notes = body.notes
    for fx_field in ("fx_currency", "fx_amount", "fx_inr_amount", "fx_rate", "fee_amount"):
        if fx_field in body.model_fields_set:
            val = getattr(body, fx_field)
            if fx_field == "fx_currency" and val:
                val = val.upper()
            setattr(txn, fx_field, val)

    lock_map = {
        "description": "description_raw", "merchant": "merchant_clean",
        "category": "user_category", "amount": "amount", "direction": "amount",
        "txn_date": "txn_date", "notes": "notes", "txn_type": "txn_type",
        "account_id": "account_id", "fx_currency": "fx_currency",
        "fx_amount": "fx_amount", "fx_inr_amount": "fx_inr_amount",
        "fx_rate": "fx_rate", "fee_amount": "fee_amount",
    }
    for source_field, locked_name in lock_map.items():
        if source_field in body.model_fields_set:
            for leg in legs:
                _lock_fields(leg, locked_name)

    if paired:
        txn.txn_type = TxnType.transfer
        txn.user_category = _TRANSFER_CATEGORY
        for sib in siblings:
            sib.txn_date = txn.txn_date
            sib.amount = -txn.amount
            sib.notes = txn.notes
            sib.merchant_clean = txn.merchant_clean
            sib.merchant_id = None
            sib.txn_type = TxnType.transfer
            sib.user_category = _TRANSFER_CATEGORY

        source_leg = next((leg for leg in legs if leg.amount < 0), None)
        dest_leg = next((leg for leg in legs if leg.amount > 0), None)
        src_h = holdings_by_id.get(source_leg.account_id) if source_leg else None
        dst_h = holdings_by_id.get(dest_leg.account_id) if dest_leg else None
        src_nick = src_h.nickname if src_h else "Account"
        dst_nick = dst_h.nickname if dst_h else "Account"
        for leg in legs:
            if leg.amount < 0:
                leg.description_raw = base_description
            else:
                leg.description_raw = build_transfer_description(
                    base_description, src_nick, dst_nick
                )
    else:
        if body.txn_type is not None or "category" in body.model_fields_set:
            txn.txn_type = resolve_txn_type(txn.user_category, body.txn_type or txn.txn_type)

    # Recompute deterministic hashes; never let an edit overwrite/uniquely
    # collide with a different transaction's source_row_hash.
    leg_ids = [leg.id for leg in legs]
    if paired:
        new_hashes = [
            (leg, manual_transfer_leg_hash(leg.txn_ref or "", leg.account_id))
            for leg in legs
        ]
        hash_values = [h for _, h in new_hashes]
        if len(set(hash_values)) != len(hash_values):
            raise HTTPException(
                status_code=409, detail="Transfer legs would share the same row hash"
            )
        coll_res = await db.execute(
            select(Transaction.id).where(
                Transaction.source_row_hash.in_(hash_values),
                Transaction.id.notin_(leg_ids),
            )
        )
        if coll_res.first() is not None:
            raise HTTPException(
                status_code=409, detail="An edited transfer leg collides with an existing transaction"
            )
        for leg, new_hash in new_hashes:
            leg.source_row_hash = new_hash
    else:
        new_hash = manual_single_hash(
            txn.account_id, txn.txn_date, txn.amount, txn.description_raw
        )
        coll_res = await db.execute(
            select(Transaction.id).where(
                Transaction.source_row_hash == new_hash,
                Transaction.id != txn.id,
            )
        )
        if coll_res.first() is not None:
            raise HTTPException(
                status_code=409, detail="Edited transaction collides with an existing transaction"
            )
        txn.source_row_hash = new_hash

    if "merchant" in body.model_fields_set and txn.merchant_clean:
        await match_new_transactions(db, person_id, legs, use_description=False)
    await db.commit()

    adjustments: list[tuple[Holding, Decimal, date]] = []
    for leg, old_account_id, old_amount, old_date in old_states:
        if (leg.account_id, leg.amount, leg.txn_date) == (old_account_id, old_amount, old_date):
            continue
        old_holding = holdings_by_id.get(old_account_id)
        if old_holding is not None:
            # Reverse the old leg's wallet effect at its old date ...
            adjustments.append((old_holding, -old_amount, old_date))
        new_holding = holdings_by_id.get(leg.account_id)
        if new_holding is not None:
            # ... then apply the post-edit leg at its new date.
            adjustments.append((new_holding, leg.amount, leg.txn_date))
    for holding, delta, dt in adjustments:
        await adjust_wallet_balance(db, holding, delta, dt)

    await db.refresh(txn)
    return await _txn_read(db, txn)


async def _cleanup_txn_links(db: DB, txn_id: UUID, person_id: UUID) -> None:
    """Clear FK references and reopen any bill settled by this transaction."""
    await db.execute(sa_delete(TransactionSplit).where(TransactionSplit.transaction_id == txn_id))
    await db.execute(
        sa_update(HoldingFlow)
        .where(HoldingFlow.linked_transaction_id == txn_id)
        .values(linked_transaction_id=None)
    )
    await db.execute(
        sa_update(Bill)
        .where(Bill.person_id == person_id, Bill.paid_txn_id == txn_id)
        .values(status="open", paid_txn_id=None, paid_at=None)
    )


@router.delete("/{txn_id}")
async def delete_manual_transaction(txn_id: UUID, db: DB, person_id: PersonID):
    """Delete a manually entered transaction (and its paired transfer leg if any)."""
    result = await db.execute(
        select(Transaction).where(Transaction.id == txn_id, Transaction.person_id == person_id)
    )
    txn = result.scalar_one_or_none()
    if txn is None:
        raise HTTPException(status_code=404, detail="Transaction not found")
    if txn.source != "manual":
        raise HTTPException(status_code=400, detail="Only manually added transactions can be deleted")

    to_delete = [txn]
    if txn.txn_ref and txn.txn_ref.startswith("manual_xfer:"):
        sib_res = await db.execute(
            select(Transaction).where(
                Transaction.person_id == person_id,
                Transaction.txn_ref == txn.txn_ref,
                Transaction.id != txn.id,
                Transaction.source == "manual",
            )
        )
        to_delete.extend(sib_res.scalars().all())

    adjustments: list[tuple[Holding, Decimal, date]] = []
    for row in to_delete:
        holding = await get_holding(db, row.account_id, person_id)
        if holding is not None:
            adjustments.append((holding, -row.amount, row.txn_date))
        await _cleanup_txn_links(db, row.id, person_id)
        await db.delete(row)

    await db.commit()

    for holding, delta, dt in adjustments:
        await adjust_wallet_balance(db, holding, delta, dt)
    return {"deleted": len(to_delete)}


