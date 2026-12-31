import uuid
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from fastapi import HTTPException

from api.models.holdings import Holding, HoldingValuation
from api.schemas.holdings import HoldingRead


# Types that represent a financial account (statements, balances, transactions)
# Unique assets/debts (property, vehicle, crypto, other_*) live here so they
# show up on /accounts for manual valuation, matching Sure's tracking types.
ACCOUNT_TYPES = frozenset([
    "savings_account", "current_account", "credit_card", "wallet", "fd", "other",
    "property", "vehicle", "crypto", "other_asset", "other_liability",
])

# Types that represent investment positions (no bank statements). PPF/NPS/Gold
# live exclusively here (and on their own /investments/{type} pages) — not in
# ACCOUNT_TYPES, so they don't also show up on /accounts.
#
# `fd` is the one deliberately dual-classified type: it stays in ACCOUNT_TYPES
# too (its CRUD/UI home is /accounts, alongside other bank-account-like
# products), but it's also a growth/interest-bearing instrument like PPF/Gold,
# so its balance counts toward /investments Overview's totals and "Balance
# Only" tile group. See docs/ctx/investments.md "Page scope" for the full
# Accounts vs Investments vs Net Worth definition.
INVESTMENT_TYPES = frozenset([
    "stock", "mutual_fund", "etf", "us_stock", "nps", "epf", "gold", "ppf", "fd",
    "crypto",
])

# Types with no statement/SMS/email ingest source — balance is either synced
# from an MCP source or entered manually via a valuation.
MANUALLY_VALUED_TYPES = frozenset([
    "ppf", "nps", "gold", "fd", "epf", "other",
    "property", "vehicle", "crypto", "other_asset", "other_liability",
])

LIABILITY_HOLDING_TYPES = frozenset(["credit_card", "other_liability"])

ALLOWED_HOLDING_TYPES = ACCOUNT_TYPES | INVESTMENT_TYPES | frozenset(["epf"])


def validate_holding_type(holding_type: str) -> str:
    cleaned = (holding_type or "").strip()
    if cleaned not in ALLOWED_HOLDING_TYPES:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown holding_type '{holding_type}'",
        )
    return cleaned


def default_is_asset(holding_type: str) -> bool:
    return holding_type not in LIABILITY_HOLDING_TYPES


async def list_holdings(
    session: AsyncSession,
    person_id: UUID,
    only_accounts: bool = False,
    only_investments: bool = False,
) -> list[Holding]:
    q = select(Holding).where(Holding.person_id == person_id)
    if only_accounts:
        q = q.where(Holding.holding_type.in_(ACCOUNT_TYPES))
    elif only_investments:
        q = q.where(Holding.holding_type.in_(INVESTMENT_TYPES))
    result = await session.execute(
        q.order_by(Holding.nickname)
    )
    return list(result.scalars())


async def get_holding(session: AsyncSession, holding_id: UUID, person_id: UUID) -> Holding | None:
    result = await session.execute(
        select(Holding).where(Holding.id == holding_id, Holding.person_id == person_id)
    )
    return result.scalar_one_or_none()


async def create_holding(
    session: AsyncSession,
    person_id: UUID,
    holding_type: str,
    nickname: str,
    institution: str | None,
    currency: str,
    is_asset: bool,
    metadata: dict | None = None,
) -> Holding:
    holding = Holding(
        id=uuid.uuid4(),
        person_id=person_id,
        holding_type=holding_type,
        nickname=nickname,
        institution=institution,
        currency=currency,
        is_asset=is_asset,
        metadata_=metadata or {},
    )
    session.add(holding)
    await session.commit()
    await session.refresh(holding)
    return holding


async def update_holding(
    session: AsyncSession,
    holding: Holding,
    nickname: str | None = None,
    institution: str | None = None,
    is_active: bool | None = None,
    metadata: dict | None = None,
) -> Holding:
    if nickname is not None:
        holding.nickname = nickname
    if institution is not None:
        holding.institution = institution
    if is_active is not None:
        holding.is_active = is_active
    if metadata is not None:
        holding.metadata_ = metadata
    await session.commit()
    await session.refresh(holding)
    return holding


async def delete_holding(session: AsyncSession, holding: Holding) -> None:
    """
    Hard-delete a holding and its valuations/flows.
    Refuses if bank-statement transactions still reference it — those carry
    real history and should be deactivated (is_active=False) instead.
    """
    from api.models.transactions import Transaction

    result = await session.execute(
        select(func.count()).select_from(Transaction).where(Transaction.account_id == holding.id)
    )
    if result.scalar_one() > 0:
        raise ValueError("Holding has linked transactions — deactivate it instead of deleting")

    from api.models.holdings import HoldingFlow
    await session.execute(
        HoldingFlow.__table__.delete().where(HoldingFlow.holding_id == holding.id)
    )
    await session.execute(
        HoldingValuation.__table__.delete().where(HoldingValuation.holding_id == holding.id)
    )
    await session.delete(holding)
    await session.commit()


async def add_manual_valuation(
    session: AsyncSession,
    holding_id: UUID,
    value: Decimal,
    as_of_date: date | None = None,
) -> None:
    """Record a user-entered balance for a holding with no ingest source (PPF, NPS, gold, ...)."""
    await upsert_holding_valuation(
        session, holding_id, as_of_date or date.today(), value, source="manual"
    )


async def upsert_holding_valuation(
    session: AsyncSession,
    holding_id: UUID,
    as_of_date: date,
    value: Decimal,
    source: str = "parser",
) -> None:
    """Insert or update the holding balance for a given date."""
    stmt = (
        pg_insert(HoldingValuation)
        .values(
            id=uuid.uuid4(),
            holding_id=holding_id,
            as_of_date=as_of_date,
            value=value,
            source=source,
        )
        .on_conflict_do_update(
            index_elements=["holding_id", "as_of_date"],
            # synced_at must be set explicitly here — the column default only
            # fires on a fresh INSERT, and a same-day re-sync (same as_of_date)
            # always hits this ON CONFLICT branch instead.
            set_={"value": value, "source": source, "synced_at": func.now()},
        )
    )
    await session.execute(stmt)
    await session.commit()


async def adjust_wallet_balance(
    session: AsyncSession,
    holding: Holding,
    delta: Decimal,
    as_of_date: date,
) -> None:
    """Increment/decrement a wallet holding's valuation when a txn is added/removed."""
    if holding.holding_type != "wallet" or delta == 0:
        return
    snaps = await get_latest_valuations(session, [holding.id])
    snap = snaps.get(holding.id)
    if snap is not None and as_of_date < snap.as_of_date:
        # A newer balance snapshot already accounts for historical dates.
        return
    new_val = (snap.value if snap else Decimal(0)) + delta
    await upsert_holding_valuation(session, holding.id, as_of_date, new_val, source="parser")


@dataclass
class ValuationSnapshot:
    value: Decimal
    as_of_date: date
    synced_at: datetime


async def get_latest_valuations(
    session: AsyncSession,
    holding_ids: list[UUID],
) -> dict[UUID, ValuationSnapshot]:
    """Return {holding_id: ValuationSnapshot} for holdings that have a valuation."""
    if not holding_ids:
        return {}

    max_dates = (
        select(
            HoldingValuation.holding_id,
            func.max(HoldingValuation.as_of_date).label("max_date"),
        )
        .where(HoldingValuation.holding_id.in_(holding_ids))
        .group_by(HoldingValuation.holding_id)
        .subquery()
    )

    stmt = select(
        HoldingValuation.holding_id,
        HoldingValuation.value,
        HoldingValuation.as_of_date,
        HoldingValuation.synced_at,
    ).join(
        max_dates,
        and_(
            HoldingValuation.holding_id == max_dates.c.holding_id,
            HoldingValuation.as_of_date == max_dates.c.max_date,
        ),
    )
    result = await session.execute(stmt)
    return {
        row.holding_id: ValuationSnapshot(
            value=row.value, as_of_date=row.as_of_date, synced_at=row.synced_at,
        )
        for row in result
    }


async def get_valuations_as_of(
    session: AsyncSession,
    holding_ids: list[UUID],
    as_of_date: date,
) -> dict[UUID, ValuationSnapshot]:
    """
    Return {holding_id: ValuationSnapshot} for the latest valuation at or
    before `as_of_date`, per holding — generalizes get_latest_valuations
    (which only ever looks at the single latest-ever snapshot) for
    reconciliation, which needs "latest at-or-before X" at both ends of an
    arbitrary date range, not just "latest overall".
    """
    if not holding_ids:
        return {}

    max_dates = (
        select(
            HoldingValuation.holding_id,
            func.max(HoldingValuation.as_of_date).label("max_date"),
        )
        .where(HoldingValuation.holding_id.in_(holding_ids))
        .where(HoldingValuation.as_of_date <= as_of_date)
        .group_by(HoldingValuation.holding_id)
        .subquery()
    )

    stmt = select(
        HoldingValuation.holding_id,
        HoldingValuation.value,
        HoldingValuation.as_of_date,
        HoldingValuation.synced_at,
    ).join(
        max_dates,
        and_(
            HoldingValuation.holding_id == max_dates.c.holding_id,
            HoldingValuation.as_of_date == max_dates.c.max_date,
        ),
    )
    result = await session.execute(stmt)
    return {
        row.holding_id: ValuationSnapshot(
            value=row.value, as_of_date=row.as_of_date, synced_at=row.synced_at,
        )
        for row in result
    }


def holding_to_read(
    h: "Holding",
    snap: "ValuationSnapshot | None" = None,
    reconciled: int | None = None,
    current_balance_inr: "Decimal | None" = None,
    fx_missing: bool = False,
) -> "HoldingRead":
    """
    Convert a Holding ORM object to HoldingRead, mapping metadata_ → metadata.
    Shared by both the holdings route and the dashboard route.
    """
    from api.schemas.holdings import HoldingRead
    native = snap.value if snap else None
    inr = current_balance_inr if current_balance_inr is not None else native
    return HoldingRead(
        id=h.id,
        holding_type=h.holding_type,
        nickname=h.nickname,
        institution=h.institution,
        currency=h.currency,
        is_asset=h.is_asset,
        is_active=h.is_active,
        metadata=h.metadata_ or {},
        current_balance=native,
        current_balance_inr=inr,
        fx_missing=fx_missing,
        balance_as_of=snap.as_of_date if snap else None,
        reconciled=reconciled,
    )
