"""
Duplicate merge review queue for near-duplicate transactions.

Never merges automatically — surfaces high-signal candidate pairs so the user
can choose to Merge (preserving notes, refs, categories, observations, and bill
links) or Keep Both (persisting the ordered pair in dismissed_duplicate_pairs).
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import and_, delete as sa_delete, func, or_, select, text, update as sa_update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.bills import Bill
from api.models.holdings import HoldingFlow
from api.models.invites import DismissedDuplicatePair
from api.models.planning import TransactionAttachment
from api.models.transactions import Transaction, TransactionSplit

_SOURCE_RANK = {
    "statement": 4,
    "pdf": 4,
    "email": 3,
    "sms": 2,
    "manual": 1,
}


def _ordered_pair(a: UUID, b: UUID) -> tuple[UUID, UUID]:
    return (a, b) if str(a) < str(b) else (b, a)


def _source_score(txn: Transaction) -> tuple[int, int, int]:
    """Higher tuple = better survivor when suggesting which row to keep."""
    not_pending = 0 if txn.is_pending else 1
    src_rank = _SOURCE_RANK.get((txn.source or "").lower(), 0)
    has_ref = 1 if txn.txn_ref else 0
    return (not_pending, src_rank, has_ref)


def _amount_tolerance(a: Decimal, b: Decimal) -> tuple[bool, Decimal]:
    diff = abs(abs(a) - abs(b))
    largest = max(abs(a), abs(b))
    limit = max(Decimal("100"), largest * Decimal("0.05"))
    return diff <= limit, diff


async def find_duplicate_candidates(
    db: AsyncSession,
    person_id: UUID,
    limit: int = 50,
    date_window_days: int = 3,
) -> list[dict]:
    """Find near-duplicate pairs within ±date_window_days and max(₹100, 5%)."""
    dismissed_rows = (
        await db.execute(
            select(DismissedDuplicatePair.txn_a_id, DismissedDuplicatePair.txn_b_id).where(
                DismissedDuplicatePair.person_id == person_id
            )
        )
    ).all()
    dismissed = {(str(a), str(b)) for a, b in dismissed_rows}

    txns = (
        await db.execute(
            select(Transaction)
            .where(Transaction.person_id == person_id)
            .order_by(Transaction.txn_date.desc(), Transaction.created_at.desc())
            .limit(600)
        )
    ).scalars().all()

    by_account: dict[UUID, list[Transaction]] = {}
    for t in txns:
        by_account.setdefault(t.account_id, []).append(t)

    candidates: list[dict] = []
    for acct_txns in by_account.values():
        n = len(acct_txns)
        for i in range(n):
            a = acct_txns[i]
            for j in range(i + 1, n):
                b = acct_txns[j]
                date_diff = abs((a.txn_date - b.txn_date).days)
                if date_diff > date_window_days:
                    continue
                if (a.amount < 0) != (b.amount < 0):
                    continue
                oa, ob = _ordered_pair(a.id, b.id)
                if (str(oa), str(ob)) in dismissed:
                    continue

                same_ref = bool(a.txn_ref and b.txn_ref and a.txn_ref.strip().lower() == b.txn_ref.strip().lower())
                within_tol, amt_diff = _amount_tolerance(a.amount, b.amount)
                if not same_ref and not within_tol:
                    continue

                if same_ref or (amt_diff == 0 and (a.is_pending != b.is_pending or a.source != b.source)):
                    confidence = "high"
                    reason = "Same reference" if same_ref else "Exact amount across sources"
                elif amt_diff == 0:
                    confidence = "medium"
                    reason = "Same amount within date window"
                else:
                    confidence = "medium"
                    reason = f"Amount differs by ₹{amt_diff:.2f}"

                keep, drop = (a, b) if _source_score(a) >= _source_score(b) else (b, a)
                candidates.append({
                    "id": f"{oa}:{ob}",
                    "keep": keep,
                    "drop": drop,
                    "confidence": confidence,
                    "reason": reason,
                    "amount_diff": amt_diff,
                    "date_diff_days": date_diff,
                })
                if len(candidates) >= limit:
                    break
            if len(candidates) >= limit:
                break
        if len(candidates) >= limit:
            break

    candidates.sort(key=lambda c: (0 if c["confidence"] == "high" else 1, c["date_diff_days"], c["amount_diff"]))
    return candidates


async def merge_transactions(
    db: AsyncSession,
    person_id: UUID,
    keep_id: UUID,
    drop_id: UUID,
) -> Transaction:
    if keep_id == drop_id:
        raise HTTPException(status_code=400, detail="Cannot merge a transaction with itself")

    rows = (
        await db.execute(
            select(Transaction).where(
                Transaction.person_id == person_id,
                Transaction.id.in_([keep_id, drop_id]),
            )
        )
    ).scalars().all()
    by_id = {t.id: t for t in rows}
    keep = by_id.get(keep_id)
    drop = by_id.get(drop_id)
    if not keep or not drop:
        raise HTTPException(status_code=404, detail="Transaction not found")
    if keep.account_id != drop.account_id:
        raise HTTPException(status_code=400, detail="Transactions must belong to the same account")

    # Preserve non-empty metadata from the dropped row onto the survivor.
    if not keep.txn_ref and drop.txn_ref:
        keep.txn_ref = drop.txn_ref
    if not keep.user_category and drop.user_category:
        keep.user_category = drop.user_category
    if not keep.category and drop.category:
        keep.category = drop.category
    if not keep.merchant_clean and drop.merchant_clean:
        keep.merchant_clean = drop.merchant_clean
    if drop.notes:
        keep.notes = f"{keep.notes}\n{drop.notes}".strip() if keep.notes else drop.notes
    if keep.is_pending and not drop.is_pending:
        keep.is_pending = False
    keep.observation_count = max(1, (keep.observation_count or 1) + (drop.observation_count or 1))
    keep.updated_at = datetime.now(timezone.utc)

    # Repoint any bill payment references and holding flows before deleting duplicate.
    await db.execute(
        sa_update(Bill).where(Bill.paid_txn_id == drop_id).values(paid_txn_id=keep_id)
    )
    await db.execute(
        sa_update(HoldingFlow).where(HoldingFlow.linked_transaction_id == drop_id).values(linked_transaction_id=keep_id)
    )
    # Remove any dismissed record referencing the dropped row.
    await db.execute(
        sa_delete(DismissedDuplicatePair).where(
            or_(
                DismissedDuplicatePair.txn_a_id == drop_id,
                DismissedDuplicatePair.txn_b_id == drop_id,
            )
        )
    )
    # Repoint transaction_observations inside a savepoint so a missing table
    # can never abort the outer Postgres transaction.
    try:
        async with db.begin_nested():
            await db.execute(
                text("UPDATE transaction_observations SET transaction_id = :keep WHERE transaction_id = :drop"),
                {"keep": str(keep_id), "drop": str(drop_id)},
            )
    except Exception:
        pass

    # Repoint receipt attachments so uploaded files stay with the surviving row
    # (their DB rows cascade-delete with `drop`, but the files on disk would leak).
    await db.execute(
        sa_update(TransactionAttachment)
        .where(TransactionAttachment.transaction_id == drop_id)
        .values(transaction_id=keep_id)
    )
    # transaction_splits has a non-cascading FK to transactions — move the
    # duplicate's splits onto the survivor when it has none, otherwise drop
    # them, so deleting `drop` can't fail with a foreign-key violation.
    keep_has_splits = (
        await db.execute(
            select(func.count())
            .select_from(TransactionSplit)
            .where(TransactionSplit.transaction_id == keep_id)
        )
    ).scalar_one() > 0
    if keep_has_splits:
        await db.execute(sa_delete(TransactionSplit).where(TransactionSplit.transaction_id == drop_id))
    else:
        await db.execute(
            sa_update(TransactionSplit)
            .where(TransactionSplit.transaction_id == drop_id)
            .values(transaction_id=keep_id)
        )

    await db.delete(drop)
    await db.commit()
    await db.refresh(keep)
    return keep


async def dismiss_duplicate_pair(
    db: AsyncSession,
    person_id: UUID,
    id_a: UUID,
    id_b: UUID,
) -> None:
    if id_a == id_b:
        raise HTTPException(status_code=400, detail="Pair IDs must differ")
    oa, ob = _ordered_pair(id_a, id_b)
    stmt = (
        pg_insert(DismissedDuplicatePair)
        .values(person_id=person_id, txn_a_id=oa, txn_b_id=ob)
        .on_conflict_do_nothing()
    )
    await db.execute(stmt)
    await db.commit()
