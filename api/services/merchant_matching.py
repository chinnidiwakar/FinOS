"""Owner-scoped exact matching. Historical rows are only changed by explicit selection."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.transactions import Merchant, Transaction, TxnType
from api.schemas.transactions import resolve_txn_type

Catalog = dict[str, Merchant]


def normalize_name(value: str | None) -> str:
    return " ".join((value or "").lower().split())


async def load_catalog(session: AsyncSession, person_id: UUID) -> Catalog:
    rows = await session.scalars(select(Merchant).where(
        or_(Merchant.person_id == person_id, Merchant.person_id.is_(None))
    ))
    # Prefer private entries, then canonical names within a scope. Two aliases
    # of the same rank are ambiguous: don't guess or fall back to a lower rank.
    choices: dict[str, tuple[tuple[bool, bool], Merchant | None]] = {}
    for merchant in rows:
        for i, name in enumerate([merchant.canonical_name, *merchant.aliases]):
            key = normalize_name(name)
            if not key:
                continue
            rank = (merchant.person_id is not None, i == 0)
            existing = choices.get(key)
            if not existing or rank > existing[0]:
                choices[key] = (rank, merchant)
            elif rank == existing[0] and existing[1] is not merchant:
                choices[key] = (rank, None)
    return {key: m for key, (_, m) in choices.items() if m is not None}


def attach(txn: Transaction, merchant: Merchant) -> None:
    txn.merchant_id = merchant.id
    txn.merchant_clean = merchant.canonical_name
    if (merchant.default_category and not txn.user_category and not txn.category
            and not txn.nature and txn.txn_type == TxnType.standard and not txn.transfer_pair_id):
        txn.category = merchant.default_category
        txn.subcategory = merchant.default_subcategory
        txn.txn_type = resolve_txn_type(txn.category, txn.txn_type)
        txn.needs_review = False


async def match_new_transactions(
    session: AsyncSession, person_id: UUID, transactions: Sequence[Transaction],
    *, use_description: bool = True,
) -> None:
    if not transactions:
        return
    catalog = await load_catalog(session, person_id)
    for txn in transactions:
        if txn.person_id != person_id:
            raise ValueError("Transaction owner mismatch")
        key = normalize_name(txn.merchant_clean)
        if not key and use_description:
            key = normalize_name(txn.description_raw)
        if merchant := catalog.get(key):
            attach(txn, merchant)


async def historical_matches(session: AsyncSession, person_id: UUID, merchant: Merchant):
    """Same exact matching as ingest, paginated in SQL, never steal another link."""
    catalog = await load_catalog(session, person_id)
    keys = [name for name, match in catalog.items() if match.id == merchant.id]
    # Stored key is the ingest matcher. Fall back to the same collapse for any
    # row written before migration 0043.
    clean = func.trim(func.regexp_replace(Transaction.merchant_clean, r"\s+", " ", "g"))
    description = func.trim(func.regexp_replace(Transaction.description_raw, r"\s+", " ", "g"))
    label = func.lower(func.coalesce(func.nullif(clean, ""), description))
    match_key = func.coalesce(Transaction.merchant_match_key, label)
    return select(Transaction).where(
        Transaction.person_id == person_id,
        or_(
            and_(Transaction.merchant_id.is_(None), match_key.in_(keys)),
            and_(Transaction.merchant_id == merchant.id,
                 Transaction.merchant_clean.is_distinct_from(merchant.canonical_name)),
        ),
    )
