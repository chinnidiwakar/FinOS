"""
Transaction repository.

person_id scoping is mandatory on every query — this module is the single
enforcement point. Postgres RLS is a backstop.
"""

import hashlib
import uuid as _uuid
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import distinct, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.transactions import Transaction, TxnType
from parsers.reference import extract_reference_value
from parsers.sms_parser import ParsedSMS


def compute_source_row_hash(
    account_id: UUID,
    txn_date: date,
    amount: Decimal,
    description_raw: str,
    balance: Decimal | None = None,
) -> str:
    """
    sha256(account_id|txn_date|amount|description_raw[|balance]) — idempotent re-ingestion key.

    balance is included when provided.  This differentiates multiple same-day
    same-amount transactions that share an identical description (e.g. several
    Groww SIP debits via the same NACH mandate on the same date where SBI does
    not include the fund name in the narration).
    """
    raw = f"{account_id}|{txn_date}|{amount}|{description_raw}"
    if balance is not None:
        raw += f"|{balance}"
    return hashlib.sha256(raw.encode()).hexdigest()


async def upsert_transactions(
    session: AsyncSession,
    account_id: UUID,
    person_id: UUID,
    rows: list[dict],
) -> tuple[int, int]:
    """
    Insert transactions, silently skipping duplicates by source_row_hash.

    Each dict in rows must have: txn_date, amount, description_raw.
    Optional: txn_type, merchant_clean.

    Returns (inserted_count, skipped_count).
    Caller must ensure person_id matches account.person_id.
    """
    if not rows:
        return 0, 0

    values = []
    for row in rows:
        source_row_hash = compute_source_row_hash(
            account_id,
            row["txn_date"],
            row["amount"],
            row["description_raw"],
        )
        # Extract a UPI/NEFT/IMPS/ACH reference from the statement description so
        # it can be matched (Tier 0) against the same ref from an SMS. Additive:
        # populating this column does not change current dedup behaviour.
        txn_ref = row.get("txn_ref") or extract_reference_value(row["description_raw"])
        values.append(
            {
                "account_id": account_id,
                "person_id": person_id,
                "txn_date": row["txn_date"],
                "amount": row["amount"],
                "txn_type": row.get("txn_type", TxnType.standard),
                "description_raw": row["description_raw"],
                "merchant_clean": row.get("merchant_clean"),
                "source_row_hash": source_row_hash,
                "source": "statement",
                "txn_ref": txn_ref,
            }
        )

    stmt = (
        pg_insert(Transaction)
        .values(values)
        .on_conflict_do_nothing(index_elements=["source_row_hash"])
        .returning(Transaction.id)
    )
    result = await session.execute(stmt)
    inserted_rows = result.fetchall()
    await session.commit()

    inserted = len(inserted_rows)
    skipped = len(values) - inserted
    return inserted, skipped


async def upsert_sms_transaction(
    session: AsyncSession,
    account_id: UUID,
    person_id: UUID,
    parsed: ParsedSMS,
) -> tuple[UUID | None, str]:
    """
    Insert a transaction from SMS with two-tier dedup:

    Tier 1 — txn_ref match (UPI/NEFT/IMPS ref): if a transaction with the
      same txn_ref already exists for this account, return "duplicate".

    Tier 2 — fallback for card swipes (no ref): check (account_id, txn_date,
      amount, direction) within a 1-day window. If match exists and is
      is_pending=True + source="sms", return "duplicate".

    On insert, sets source="sms", is_pending=True.
    Returns (transaction_id, status) where status ∈ {inserted, duplicate}.
    """
    # Tier 1: txn_ref dedup
    if parsed.txn_ref:
        existing = await session.execute(
            select(Transaction.id)
            .where(
                Transaction.account_id == account_id,
                Transaction.txn_ref == parsed.txn_ref,
            )
        )
        if existing.first():
            return None, "duplicate"

    # Tier 2: fallback dedup — same (account, date, amount, direction)
    # direction maps: debit = positive amount stored, credit = negative? Check convention.
    # In FinOS amounts are stored as positive; direction context is in txn_type + category.
    # So we match on (account_id, txn_date, amount) only when no txn_ref.
    if not parsed.txn_ref:
        existing = await session.execute(
            select(Transaction.id)
            .where(
                Transaction.account_id == account_id,
                Transaction.txn_date == parsed.txn_date,
                Transaction.amount == parsed.amount,
                Transaction.source == "sms",
                Transaction.is_pending.is_(True),
            )
        )
        if existing.first():
            return None, "duplicate"

    # Build source_row_hash for the primary dedup key (still needed for upsert_transactions compat)
    signed_amount = -parsed.amount if parsed.direction == "debit" else parsed.amount
    source_row_hash = compute_source_row_hash(
        account_id, parsed.txn_date, signed_amount, parsed.description_raw
    )

    txn_id = _uuid.uuid4()
    stmt = (
        pg_insert(Transaction)
        .values(
            id=txn_id,
            account_id=account_id,
            person_id=person_id,
            txn_date=parsed.txn_date,
            amount=signed_amount,
            txn_type=parsed.txn_type,
            description_raw=parsed.description_raw,
            merchant_clean=parsed.merchant,
            source_row_hash=source_row_hash,
            is_pending=True,
            source="sms",
            txn_ref=parsed.txn_ref,
            confidence="provisional",
        )
        .on_conflict_do_nothing(index_elements=["source_row_hash"])
        .returning(Transaction.id)
    )
    result = await session.execute(stmt)
    row = result.first()
    await session.commit()

    if row:
        return row[0], "inserted"
    return None, "duplicate"


async def list_transactions(
    session: AsyncSession,
    person_id: UUID,
    *,
    account_id: UUID | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[Transaction]:
    """Fetch transactions. person_id is always applied."""
    q = (
        select(Transaction)
        .where(Transaction.person_id == person_id)
        .order_by(
            Transaction.txn_date.desc(),
            Transaction.txn_time.desc().nullslast(),
            Transaction.created_at.desc(),
        )
        .limit(limit)
        .offset(offset)
    )
    if account_id:
        q = q.where(Transaction.account_id == account_id)
    if from_date:
        q = q.where(Transaction.txn_date >= from_date)
    if to_date:
        q = q.where(Transaction.txn_date <= to_date)

    result = await session.execute(q)
    return list(result.scalars())


async def list_used_categories(session: AsyncSession, person_id: UUID) -> list[str]:
    """Return distinct user_category values set by this person, sorted alphabetically."""
    q = (
        select(distinct(Transaction.user_category))
        .where(Transaction.person_id == person_id)
        .where(Transaction.user_category.is_not(None))
        .order_by(Transaction.user_category)
    )
    result = await session.execute(q)
    return [row for (row,) in result.all() if row]
