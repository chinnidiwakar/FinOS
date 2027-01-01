"""
Investments portfolio — stocks, ETFs, and mutual funds from the DB.
"""

from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from api.core.deps import DB, PersonID
from api.models.holdings import Holding, HoldingValuation
from api.models.sure_advanced import Loan
from api.models.transactions import Transaction
from api.repos.holdings import INVESTMENT_TYPES, get_latest_valuations
from api.services.fx import latest_rates_to_inr
from api.services.net_worth import inr_value_for_holding, unlinked_loan_liability

router = APIRouter()


class InvestmentHolding(BaseModel):
    id: UUID
    holding_type: str          # stock (ETFs merged in) | mutual_fund | us_stock
    subtype: str | None        # assetclass_l2 for MFs; None for equities
    nickname: str
    trading_symbol: str | None
    isin: str | None
    investment_code: str | None  # for MFs
    quantity: float
    average_price: float
    invested_value: float
    current_value: float | None
    pnl: float | None
    pnl_pct: float | None
    broker: str | None
    balance_as_of: str | None


class TypeSummary(BaseModel):
    holding_type: str
    label: str
    count: int
    invested: float
    current: float
    pnl: float | None
    pnl_pct: float | None
    # False when no holding in this type has a recorded cost basis (e.g. PPF,
    # manually-added Gold) — there's nothing to compute a return from, so the
    # UI segregates these into a "Balance Only" section instead of showing a
    # misleading pnl=full-balance / pnl_pct=0% pairing.
    tracks_returns: bool
    # Most recent valuation date among this bucket's holdings — lets the UI
    # flag a type whose pricing job hasn't run recently (e.g. Groww synced
    # today but a manual-only holding hasn't been touched in months).
    last_synced: str | None
    # Real sync timestamp (vs. last_synced's trading-day date) — for the
    # relative-time "Updated Xh ago" freshness label. Additive: last_synced
    # keeps its exact current meaning/consumers (incl. the KMP mobile app).
    last_synced_at: str | None = None


class PortfolioSummary(BaseModel):
    total_invested: float
    total_current: float
    total_pnl: float
    total_pnl_pct: float
    last_synced: str | None
    last_synced_at: str | None = None
    by_type: list[TypeSummary]
    holdings: list[InvestmentHolding]


_TYPE_LABELS = {
    "stock":       "Stocks",
    "etf":         "ETFs",
    "mutual_fund": "Mutual Funds",
    "us_stock":    "US Stocks",
    "nps":         "NPS",
    "gold":        "Gold",
    "ppf":         "PPF",
    "fd":          "Fixed Deposits",
    "crypto":      "Crypto",
}

_TYPE_GROUP: dict[str, str] = {}


@router.get("/portfolio", response_model=PortfolioSummary)
async def get_portfolio(db: DB, person_id: PersonID):
    result = await db.execute(
        select(Holding)
        .where(Holding.person_id == person_id)
        .where(Holding.holding_type.in_(INVESTMENT_TYPES))
        .where(Holding.is_active)
        .order_by(Holding.holding_type, Holding.nickname)
    )
    holdings = list(result.scalars())

    if not holdings:
        return PortfolioSummary(
            total_invested=0, total_current=0, total_pnl=0, total_pnl_pct=0,
            last_synced=None, last_synced_at=None, by_type=[], holdings=[],
        )

    snapshots = await get_latest_valuations(db, [h.id for h in holdings])

    # The page header captions this date "Equity · ETFs · Mutual Funds" —
    # scope last_synced to match that claim. NPS/PPF/US stocks/Gold sync on
    # far slower (often manual, conversational-only) cadences; folding them
    # into the max() used to make the header claim "as of today" even when
    # those types hadn't synced in weeks. Per-type staleness is still shown
    # correctly on each TypeSummary tile via its own last_synced below.
    _HEADER_SYNC_TYPES = {"stock", "etf", "mutual_fund"}
    header_holding_ids = {h.id for h in holdings if h.holding_type in _HEADER_SYNC_TYPES}
    last_synced = max(
        (s.as_of_date for hid, s in snapshots.items() if hid in header_holding_ids),
        default=None,
    )
    last_synced_at = max(
        (s.synced_at for hid, s in snapshots.items() if hid in header_holding_ids),
        default=None,
    )

    rows: list[InvestmentHolding] = []
    type_buckets: dict[str, dict] = {}
    total_invested      = 0.0
    total_current       = 0.0
    # Only current_value from holdings that actually have a recorded cost
    # basis feeds total_pnl/total_pnl_pct — a PPF/Gold balance is real net
    # worth (it's in total_current) but isn't "profit" since there's nothing
    # to compare it against.
    total_current_basis = 0.0
    total_basis_invested = 0.0

    for h in holdings:
        m    = h.metadata_ or {}
        snap = snapshots.get(h.id)
        has_cost_basis = "invested_value" in m or "invested_amount" in m
        iv   = float(m.get("invested_value") or m.get("invested_amount") or 0)
        cv   = float(snap.value) if snap else None
        if has_cost_basis:
            pnl  = float(m["pnl"]) if m.get("pnl") is not None else (cv - iv if cv is not None else None)
            ppct = float(m["pnl_pct"]) if m.get("pnl_pct") is not None else ((pnl / iv * 100) if pnl is not None and iv else (0.0 if pnl is not None else None))
        else:
            pnl  = None
            ppct = None

        total_invested += iv
        if cv is not None:
            total_current += cv
            if has_cost_basis:
                total_current_basis += cv
                total_basis_invested += iv

        # Accumulate per-type totals (ETFs merged into the Stocks bucket)
        t = _TYPE_GROUP.get(h.holding_type, h.holding_type)
        if t not in type_buckets:
            type_buckets[t] = {
                "count": 0, "invested": 0.0, "current": 0.0, "current_basis": 0.0,
                "basis_invested": 0.0, "tracks_returns": False,
                "last_synced": None, "last_synced_at": None,
            }
        type_buckets[t]["count"]    += 1
        type_buckets[t]["invested"] += iv
        if cv is not None:
            type_buckets[t]["current"] += cv
            if has_cost_basis:
                type_buckets[t]["current_basis"] += cv
                type_buckets[t]["basis_invested"] += iv
        if has_cost_basis and cv is not None:
            type_buckets[t]["tracks_returns"] = True
        if snap is not None:
            prev = type_buckets[t]["last_synced"]
            if prev is None or snap.as_of_date > prev:
                type_buckets[t]["last_synced"] = snap.as_of_date
            prev_synced_at = type_buckets[t]["last_synced_at"]
            if prev_synced_at is None or snap.synced_at > prev_synced_at:
                type_buckets[t]["last_synced_at"] = snap.synced_at

        rows.append(InvestmentHolding(
            id=h.id,
            holding_type=t,
            subtype=m.get("subtype"),
            nickname=h.nickname,
            trading_symbol=m.get("trading_symbol"),
            isin=m.get("isin"),
            investment_code=m.get("investment_code"),
            quantity=float(m.get("quantity") or m.get("quantity_grams") or m.get("units") or 0),
            average_price=float(m.get("average_price") or m.get("unit_price") or 0),
            invested_value=iv,
            current_value=cv,
            pnl=pnl if cv is not None else None,
            pnl_pct=ppct if cv is not None else None,
            broker=m.get("broker"),
            balance_as_of=str(snap.as_of_date) if snap else None,
        ))

    # Sort each type by current_value desc
    rows.sort(key=lambda x: (x.holding_type, -(x.current_value or 0)))

    by_type = []
    for t, b in sorted(type_buckets.items()):
        if b["tracks_returns"]:
            pnl  = b["current_basis"] - b["basis_invested"]
            ppct = (pnl / b["basis_invested"] * 100) if b["basis_invested"] else 0.0
        else:
            pnl  = None
            ppct = None
        by_type.append(TypeSummary(
            holding_type=t,
            label=_TYPE_LABELS.get(t, t.replace("_", " ").title()),
            count=b["count"],
            invested=b["invested"],
            current=b["current"],
            pnl=pnl,
            pnl_pct=ppct,
            tracks_returns=b["tracks_returns"],
            last_synced=str(b["last_synced"]) if b["last_synced"] else None,
            last_synced_at=b["last_synced_at"].isoformat() if b["last_synced_at"] else None,
        ))

    total_pnl     = total_current_basis - total_basis_invested
    total_pnl_pct = (total_pnl / total_basis_invested * 100) if total_basis_invested else 0

    return PortfolioSummary(
        total_invested=total_invested,
        total_current=total_current,
        total_pnl=total_pnl,
        total_pnl_pct=total_pnl_pct,
        last_synced=str(last_synced) if last_synced else None,
        last_synced_at=last_synced_at.isoformat() if last_synced_at else None,
        by_type=by_type,
        holdings=rows,
    )


class NetWorthPoint(BaseModel):
    date: str
    net_worth: float
    net_worth_own: float | None = None
    total_assets: float
    total_liabilities: float


@router.get("/net-worth-history", response_model=list[NetWorthPoint])
async def get_net_worth_history(db: DB, person_id: PersonID):
    """
    Return net worth over time. For every distinct valuation date across all
    holdings, each holding contributes its own LATEST valuation on or before
    that date (carried forward — a holding that wasn't re-valued on a given
    date still counts at its last known value, instead of dropping to 0).
    Future-dated valuations (e.g. a CC statement's payment-due date) are
    excluded from the date axis. Non-INR holdings convert with the latest
    stored FX rate; unlinked active loans count as liabilities from start_date.
    """
    today = date.today()
    holdings = list((await db.execute(
        select(Holding).where(Holding.person_id == person_id, Holding.is_active)
    )).scalars())
    if not holdings:
        loans_only = list((await db.execute(
            select(Loan).where(Loan.person_id == person_id, Loan.is_active)
        )).scalars())
        liability = unlinked_loan_liability(loans_only)
        if liability == 0:
            return []
        return [NetWorthPoint(
            date=str(today), net_worth=float(-liability), net_worth_own=float(-liability),
            total_assets=0, total_liabilities=float(liability),
        )]

    holding_ids = [h.id for h in holdings]
    valuations = list((await db.execute(
        select(HoldingValuation)
        .where(
            HoldingValuation.holding_id.in_(holding_ids),
            HoldingValuation.as_of_date <= today,
        )
        .order_by(HoldingValuation.holding_id, HoldingValuation.as_of_date)
    )).scalars())
    by_holding: dict = {h.id: [] for h in holdings}
    dates: set[date] = set()
    for row in valuations:
        by_holding[row.holding_id].append(row)
        dates.add(row.as_of_date)

    loans = list((await db.execute(select(Loan).where(Loan.person_id == person_id))).scalars())
    for loan in loans:
        if loan.is_active and loan.holding_id is None and loan.start_date <= today:
            dates.add(loan.start_date)

    if not dates:
        return []

    counterparties = list((await db.execute(
        select(Transaction.txn_date, Transaction.amount).where(
            Transaction.person_id == person_id,
            Transaction.nature.isnot(None),
        )
    )).all())
    rates = await latest_rates_to_inr(db)
    holding_by_id = {h.id: h for h in holdings}

    points: list[NetWorthPoint] = []
    for day in sorted(dates):
        assets = Decimal(0)
        liabilities = Decimal(0)
        for hid, rows in by_holding.items():
            latest = None
            for row in rows:
                if row.as_of_date <= day:
                    latest = row
                else:
                    break
            if latest is None:
                continue
            holding = holding_by_id[hid]
            inr, _ = inr_value_for_holding(holding, latest.value, rates)
            if holding.is_asset:
                assets += inr
            else:
                liabilities += inr
        loan_slice = [
            loan for loan in loans
            if loan.start_date <= day
        ]
        liabilities += unlinked_loan_liability(loan_slice)
        net = assets - liabilities
        counterparty_net = sum(
            (Decimal(str(amount)) for txn_date, amount in counterparties if txn_date <= day),
            Decimal(0),
        )
        points.append(NetWorthPoint(
            date=str(day),
            net_worth=float(net),
            net_worth_own=float(net - counterparty_net),
            total_assets=float(assets),
            total_liabilities=float(liabilities),
        ))
    return points


