"""Valuation-first portfolio analytics: TWR, risk, allocation targets, X-ray, limited XIRR."""

from __future__ import annotations

import math
import statistics
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.holdings import Holding, HoldingValuation
from api.models.portfolio_analytics import PortfolioTarget
from api.models.transactions import Transaction, TxnType
from api.repos.holdings import INVESTMENT_TYPES
from api.schemas.portfolio_analytics import (
    AllocationBucket,
    AllocationRead,
    CoverageInfo,
    HoldingXirr,
    IndexPoint,
    PerformanceRead,
    RebalanceAction,
    RiskMetrics,
    TargetInput,
    XrayCheck,
    XrayRead,
)
from api.services.fx import latest_rates_to_inr

PERIOD_DAYS: dict[str, int | None] = {
    "1M": 30, "3M": 91, "6M": 182, "1Y": 365, "3Y": 1095, "ALL": None,
}
BUCKET_ORDER = ["equity", "debt", "gold", "crypto", "cash", "other"]
BUCKET_LABELS = {
    "equity": "Equity", "debt": "Debt", "gold": "Gold", "crypto": "Crypto",
    "cash": "Cash", "other": "Other",
}
RISK_FREE_RATE = 0.06
DRIFT_BAND_PP = 5.0
LIQUID_TYPES = {"savings_account", "current_account", "wallet", "fd"}


# ── Pure math ──────────────────────────────────────────────────────────────────

def chain_index(values: list[float]) -> list[float]:
    if not values:
        return []
    base = values[0]
    if base <= 0:
        return [100.0 for _ in values]
    return [round(v / base * 100, 2) for v in values]


def twr_pct(values: list[float]) -> float | None:
    if len(values) < 2 or values[0] <= 0:
        return None
    return round((values[-1] / values[0] - 1) * 100, 2)


def _returns(values: list[float]) -> list[float]:
    out = []
    for i in range(1, len(values)):
        prev, cur = values[i - 1], values[i]
        if prev > 0:
            out.append(cur / prev - 1)
    return out


def annualized_volatility(returns: list[float]) -> float | None:
    if len(returns) < 2:
        return None
    return round(statistics.stdev(returns) * math.sqrt(252) * 100, 2)


def sharpe_ratio(returns: list[float]) -> float | None:
    if len(returns) < 2:
        return None
    vol = statistics.stdev(returns)
    if vol <= 0:
        return None
    return round((statistics.mean(returns) * 252 - RISK_FREE_RATE) / (vol * math.sqrt(252)), 2)


def sortino_ratio(returns: list[float]) -> float | None:
    downside = [r for r in returns if r < 0]
    if len(returns) < 2 or len(downside) < 2:
        return None
    dvol = math.sqrt(sum(r * r for r in downside) / len(downside))
    if dvol <= 0:
        return None
    return round((statistics.mean(returns) * 252 - RISK_FREE_RATE) / (dvol * math.sqrt(252)), 2)


def max_drawdown(values: list[float]) -> tuple[float, int, int] | None:
    if not values:
        return None
    peak = values[0]
    peak_idx = 0
    best = 0.0
    best_peak = 0
    best_trough = 0
    for i, v in enumerate(values):
        if v > peak:
            peak = v
            peak_idx = i
        if peak > 0:
            dd = (peak - v) / peak
            if dd > best:
                best = dd
                best_peak = peak_idx
                best_trough = i
    return round(best * 100, 2), best_peak, best_trough


def xirr(cashflows: list[tuple[date, Decimal]]) -> float | None:
    """Annualised IRR (%) for dated signed cashflows; None if unsolvable."""
    flows = [(d, Decimal(str(a))) for d, a in cashflows if Decimal(str(a)) != 0]
    if len(flows) < 2:
        return None
    if not (any(a > 0 for _, a in flows) and any(a < 0 for _, a in flows)):
        return None
    d0 = min(d for d, _ in flows)

    def npv(rate: float) -> float:
        return sum(float(a) / ((1 + rate) ** ((d - d0).days / 365.0)) for d, a in flows)

    lo, hi = -0.9999, 10.0
    f_lo, f_hi = npv(lo), npv(hi)
    if f_lo == 0:
        return 0.0
    if f_lo * f_hi > 0:
        hi = 1000.0
        f_hi = npv(hi)
        if f_lo * f_hi > 0:
            return None
    for _ in range(200):
        mid = (lo + hi) / 2
        f_mid = npv(mid)
        if abs(f_mid) < 1e-7:
            return round(mid * 100, 2)
        if f_lo * f_mid <= 0:
            hi = mid
        else:
            lo = mid
            f_lo = f_mid
    return round(((lo + hi) / 2) * 100, 2)


def bucket_for_holding(holding: Holding) -> str:
    t = holding.holding_type
    if t in {"stock", "etf", "mutual_fund", "us_stock"}:
        return "equity"
    if t in {"fd", "ppf", "epf", "nps"}:
        return "debt"
    if t == "gold":
        return "gold"
    if t == "crypto":
        return "crypto"
    if t in {"savings_account", "current_account", "wallet"}:
        return "cash"
    return "other"


def compute_drift_and_rebalance(
    current: dict[str, Decimal], targets: dict[str, float]
) -> tuple[list[AllocationBucket], list[RebalanceAction]]:
    total = sum(current.values(), Decimal("0"))
    buckets: list[AllocationBucket] = []
    plan: list[RebalanceAction] = []
    keys = [b for b in BUCKET_ORDER if b in current or b in targets]
    for extra in sorted(set(current) | set(targets) - set(keys)):
        keys.append(extra)
    for bucket in keys:
        value = current.get(bucket, Decimal("0"))
        cur_pct = round(float(value / total * 100), 2) if total > 0 else 0.0
        target = targets.get(bucket)
        drift = round(cur_pct - target, 2) if target is not None else None
        if target is None:
            status = "no_target"
        elif abs(drift or 0) <= DRIFT_BAND_PP:
            status = "on_track"
        else:
            status = "over" if (drift or 0) > 0 else "under"
        buckets.append(
            AllocationBucket(
                bucket=bucket,
                label=BUCKET_LABELS.get(bucket, bucket.title()),
                current_value=value,
                current_pct=cur_pct,
                target_pct=target,
                drift_pp=drift,
                status=status,
            )
        )
        if target is not None and total > 0:
            if status == "on_track":
                plan.append(RebalanceAction(bucket=bucket, action="hold", amount_inr=Decimal("0.00")))
                continue
            amount = (total * Decimal(str(target - cur_pct)) / Decimal("100")).quantize(Decimal("0.01"))
            threshold = max(Decimal("1"), (total * Decimal("0.005")).quantize(Decimal("0.01")))
            if abs(amount) < threshold:
                plan.append(RebalanceAction(bucket=bucket, action="hold", amount_inr=Decimal("0.00")))
            else:
                action = "buy" if amount > 0 else "sell"
                plan.append(RebalanceAction(bucket=bucket, action=action, amount_inr=abs(amount)))
    return buckets, plan


def validate_targets(targets: list[TargetInput]) -> list[TargetInput]:
    seen = set()
    chosen: list[TargetInput] = []
    for t in targets:
        if t.bucket not in BUCKET_LABELS:
            raise ValueError(f"Unknown allocation bucket: {t.bucket}")
        if t.bucket in seen:
            raise ValueError(f"Duplicate bucket: {t.bucket}")
        seen.add(t.bucket)
        if t.target_pct is None:
            continue
        if t.target_pct < 0 or t.target_pct > 100:
            raise ValueError("Each target must be between 0 and 100")
        chosen.append(t)
    if not chosen:
        return []
    total = sum(float(t.target_pct) for t in chosen)
    if abs(total - 100.0) > 0.5:
        raise ValueError("Targets must add up to 100%")
    return chosen


# ── Data loading ───────────────────────────────────────────────────────────────

async def _investable_data(db: AsyncSession, person_id: UUID):
    holdings = list(
        (
            await db.execute(
                select(Holding).where(
                    Holding.person_id == person_id,
                    Holding.is_active.is_(True),
                    Holding.is_asset.is_(True),
                    Holding.holding_type.in_(INVESTMENT_TYPES),
                )
            )
        ).scalars()
    )
    if not holdings:
        rates = {}
        def convert(amount: Decimal, _currency: str | None) -> Decimal:
            return amount
        return holdings, {}, [], convert, {}

    ids = [h.id for h in holdings]
    valuations = list(
        (
            await db.execute(
                select(HoldingValuation)
                .where(HoldingValuation.holding_id.in_(ids))
                .order_by(HoldingValuation.as_of_date, HoldingValuation.id)
            )
        ).scalars()
    )
    rates = await latest_rates_to_inr(db)

    def convert(amount: Decimal, currency: str | None) -> Decimal:
        ccy = (currency or "INR").upper()
        if ccy == "INR":
            return amount
        rate = rates.get((ccy, "INR"))
        if rate is None:
            return amount
        return (amount * rate).quantize(Decimal("0.01"))

    series: dict[UUID, list[tuple[date, Decimal]]] = {}
    for v in valuations:
        series.setdefault(v.holding_id, []).append((v.as_of_date, Decimal(str(v.value))))

    dates = sorted({d for rows in series.values() for d, _ in rows})
    pointers = {h.id: 0 for h in holdings}
    latest: dict[UUID, Decimal] = {}
    points: list[tuple[date, Decimal]] = []
    for day in dates:
        total = Decimal("0")
        for h in holdings:
            rows = series.get(h.id, [])
            while pointers[h.id] < len(rows) and rows[pointers[h.id]][0] <= day:
                latest[h.id] = rows[pointers[h.id]][1]
                pointers[h.id] += 1
            if h.id in latest:
                total += convert(latest[h.id], h.currency)
        points.append((day, total))
    return holdings, series, points, convert, latest


async def performance(db: AsyncSession, person_id: UUID, period: str = "1Y") -> PerformanceRead:
    if period not in PERIOD_DAYS:
        raise ValueError(f"period must be one of: {', '.join(PERIOD_DAYS)}")
    holdings, _series, points, convert, latest = await _investable_data(db, person_id)
    days = PERIOD_DAYS[period]
    cutoff = date.today() - timedelta(days=days) if days else None
    filtered = [(d, v) for d, v in points if cutoff is None or d >= cutoff]
    values = [float(v) for _, v in filtered]
    indices = chain_index(values)
    risk = RiskMetrics(observations=len(values))
    notes = ["TWR is snapshot-based; contributions and withdrawals can inflate it."]

    if filtered:
        dd = max_drawdown(values)
        if dd is not None:
            pct, peak_idx, trough_idx = dd
            risk.max_drawdown_pct = pct
            risk.peak_date = filtered[peak_idx][0]
            risk.trough_date = filtered[trough_idx][0]
        span_days = (filtered[-1][0] - filtered[0][0]).days
        if len(values) >= 20 and span_days >= 60:
            rets = _returns(values)
            risk.volatility_pct = annualized_volatility(rets)
            risk.sharpe = sharpe_ratio(rets)
            risk.sortino = sortino_ratio(rets)
        else:
            notes.append("Risk metrics need at least 20 snapshots over 60 days.")

    xirrs: list[HoldingXirr] = []
    for h in holdings:
        nickname = h.nickname or h.holding_type.replace("_", " ")
        meta = h.metadata_ if isinstance(h.metadata_, dict) else {}
        if h.holding_type == "gold" and isinstance(meta.get("purchases"), list):
            flows: list[tuple[date, Decimal]] = []
            for lot in meta["purchases"]:
                if not isinstance(lot, dict):
                    continue
                cost = lot.get("total_cost_inr") or lot.get("total_cost")
                try:
                    d = date.fromisoformat(str(lot.get("date"))[:10])
                    amt = Decimal(str(cost))
                except Exception:
                    continue
                if amt > 0:
                    flows.append((d, -amt))
            current = convert(latest[h.id], h.currency) if h.id in latest else Decimal("0")
            if flows and current > 0:
                rate = xirr([*flows, (date.today(), current)])
                xirrs.append(
                    HoldingXirr(
                        holding_id=h.id, nickname=nickname, xirr_pct=rate, basis="gold_lots",
                        reason=None if rate is not None else "Could not solve XIRR from purchase lots",
                    )
                )
            else:
                xirrs.append(
                    HoldingXirr(
                        holding_id=h.id, nickname=nickname, basis="gold_lots",
                        reason="No dated purchase lots or current value",
                    )
                )
        elif h.holding_type == "nps" and meta.get("xirr") not in (None, ""):
            try:
                rate = round(float(meta["xirr"]), 2)
            except (TypeError, ValueError):
                rate = None
            xirrs.append(
                HoldingXirr(
                    holding_id=h.id, nickname=nickname, xirr_pct=rate, basis="nps_reported",
                    reason=None if rate is not None else "needs purchase/sale cashflows",
                )
            )
        else:
            xirrs.append(
                HoldingXirr(
                    holding_id=h.id, nickname=nickname,
                    reason="needs purchase/sale cashflows",
                )
            )

    return PerformanceRead(
        period=period,
        start_date=filtered[0][0] if filtered else None,
        end_date=filtered[-1][0] if filtered else None,
        twr_pct=twr_pct(values),
        index_series=[
            IndexPoint(date=d, index=i, value=v)
            for (d, v), i in zip(filtered, indices)
        ],
        risk=risk,
        xirr=xirrs,
        coverage=CoverageInfo(
            snapshot_from=points[0][0] if points else None,
            snapshot_to=points[-1][0] if points else None,
            snapshot_count=len(points),
            notes=notes,
        ),
    )


async def _asset_holdings_with_values(db: AsyncSession, person_id: UUID):
    holdings = list(
        (
            await db.execute(
                select(Holding).where(
                    Holding.person_id == person_id,
                    Holding.is_active.is_(True),
                    Holding.is_asset.is_(True),
                )
            )
        ).scalars()
    )
    if not holdings:
        return [], {}, lambda amount, _c: amount
    ids = [h.id for h in holdings]
    valuations = list(
        (
            await db.execute(
                select(HoldingValuation)
                .where(HoldingValuation.holding_id.in_(ids))
                .order_by(HoldingValuation.as_of_date)
            )
        ).scalars()
    )
    rates = await latest_rates_to_inr(db)

    def convert(amount: Decimal, currency: str | None) -> Decimal:
        ccy = (currency or "INR").upper()
        if ccy == "INR":
            return amount
        rate = rates.get((ccy, "INR"))
        return (amount * rate).quantize(Decimal("0.01")) if rate else amount

    latest: dict[UUID, Decimal] = {}
    for v in valuations:
        latest[v.holding_id] = Decimal(str(v.value))
    values = {
        h.id: convert(latest[h.id], h.currency) for h in holdings if h.id in latest
    }
    return holdings, values, convert


async def xray(db: AsyncSession, person_id: UUID) -> XrayRead:
    holdings, values, _convert = await _asset_holdings_with_values(db, person_id)
    total = sum(values.values(), Decimal("0"))
    checks: list[XrayCheck] = []

    if total <= 0 or not holdings:
        return XrayRead(
            checks=[
                XrayCheck(id="coverage", title="Portfolio data", status="warn",
                          value="No valuations yet", detail="Add holdings and valuations to run X-ray checks."),
            ]
        )

    weights = sorted(
        ((h, float(values.get(h.id, Decimal("0")) / total * 100)) for h in holdings),
        key=lambda x: x[1], reverse=True,
    )
    top_h, top_pct = weights[0]
    top3 = round(sum(w for _, w in weights[:3]), 1)
    conc_status = "risk" if top_pct > 25 else "warn" if top_pct > 15 else "ok"
    checks.append(
        XrayCheck(
            id="concentration", title="Concentration", status=conc_status,
            value=f"{top_pct:.1f}% top holding",
            detail=f"{top_h.nickname or top_h.holding_type} is your largest position; top 3 holdings are {top3}%.",
        )
    )

    non_inr = sum(
        (float(values.get(h.id, Decimal("0"))) for h in holdings if (h.currency or "INR").upper() != "INR"),
        0.0,
    )
    non_inr_pct = round(non_inr / float(total) * 100, 1)
    checks.append(
        XrayCheck(
            id="currency", title="Currency exposure",
            status="risk" if non_inr_pct > 50 else "warn" if non_inr_pct > 25 else "ok",
            value=f"{non_inr_pct}% non-INR",
            detail="Share of portfolio value held in non-INR currencies.",
        )
    )

    bucket_vals: dict[str, Decimal] = {}
    for h in holdings:
        bucket_vals[bucket_for_holding(h)] = bucket_vals.get(bucket_for_holding(h), Decimal("0")) + values.get(h.id, Decimal("0"))
    mix = ", ".join(
        f"{BUCKET_LABELS.get(b, b)} {float(v / total * 100):.0f}%"
        for b, v in sorted(bucket_vals.items(), key=lambda kv: kv[1], reverse=True)
    )
    max_mix = max((float(v / total * 100) for v in bucket_vals.values()), default=0.0)
    checks.append(
        XrayCheck(
            id="asset_class", title="Asset class mix",
            status="warn" if max_mix > 60 else "ok",
            value=f"{max_mix:.0f}% in largest bucket", detail=mix,
        )
    )

    liquid_val = sum(
        (values.get(h.id, Decimal("0")) for h in holdings if h.holding_type in LIQUID_TYPES),
        Decimal("0"),
    )
    illiquid_pct = round(float((total - liquid_val) / total * 100), 1)
    checks.append(
        XrayCheck(
            id="liquidity", title="Liquidity",
            status="risk" if illiquid_pct > 80 else "warn" if illiquid_pct > 50 else "ok",
            value=f"{illiquid_pct}% illiquid",
            detail="Share of assets outside cash, wallet and fixed deposits.",
        )
    )

    since = date.today() - timedelta(days=92)
    spend_sum = (
        await db.execute(
            select(func.coalesce(func.sum(Transaction.amount), 0)).where(
                Transaction.person_id == person_id,
                Transaction.nature.is_(None),
                Transaction.txn_type.notin_([TxnType.transfer, TxnType.cc_payment, TxnType.investment]),
                Transaction.txn_date >= since,
                Transaction.amount < 0,
            )
        )
    ).scalar_one()
    monthly_spend = abs(Decimal(str(spend_sum))) / Decimal("3")
    if monthly_spend > 0:
        months = float(liquid_val / monthly_spend)
        ef_status = "ok" if months >= 6 else "warn" if months >= 3 else "risk"
        ef_value = f"{months:.1f} months"
        ef_detail = "Liquid assets cover this many months of average spending."
    else:
        ef_status = "ok"
        ef_value = "No spending history"
        ef_detail = "Add transactions to estimate emergency-fund months."
    checks.append(
        XrayCheck(id="emergency_fund", title="Emergency fund", status=ef_status, value=ef_value, detail=ef_detail)
    )

    with_basis = sum(
        1
        for h in holdings
        if isinstance(h.metadata_, dict)
        and ("invested_value" in h.metadata_ or "invested_amount" in h.metadata_)
    )
    coverage_pct = round(with_basis / len(holdings) * 100, 1)
    checks.append(
        XrayCheck(
            id="coverage", title="Cost-basis coverage",
            status="ok" if coverage_pct >= 80 else "warn",
            value=f"{coverage_pct:.0f}% tracked",
            detail=f"{with_basis} of {len(holdings)} holdings carry invested cost metadata.",
        )
    )
    return XrayRead(checks=checks)


async def _targets_map(db: AsyncSession, person_id: UUID) -> dict[str, float]:
    rows = (
        await db.execute(select(PortfolioTarget).where(PortfolioTarget.person_id == person_id))
    ).scalars().all()
    return {r.bucket: float(r.target_pct) for r in rows}


async def allocation(db: AsyncSession, person_id: UUID) -> AllocationRead:
    holdings, _series, _points, _convert, latest = await _investable_data(db, person_id)
    _h, _v, convert = await _asset_holdings_with_values(db, person_id)

    current: dict[str, Decimal] = {}
    for h in holdings:
        bucket = bucket_for_holding(h)
        value = convert(latest[h.id], h.currency) if h.id in latest else Decimal("0")
        current[bucket] = current.get(bucket, Decimal("0")) + value
    targets = await _targets_map(db, person_id)
    buckets, plan = compute_drift_and_rebalance(current, targets)
    return AllocationRead(
        total_value=sum(current.values(), Decimal("0")),
        buckets=buckets,
        rebalance_plan=plan,
        targets_set=bool(targets),
    )


async def save_targets(db: AsyncSession, person_id: UUID, targets: list[TargetInput]) -> None:
    chosen = validate_targets(targets)
    await db.execute(delete(PortfolioTarget).where(PortfolioTarget.person_id == person_id))
    for t in chosen:
        db.add(
            PortfolioTarget(
                person_id=person_id,
                bucket=t.bucket,
                target_pct=Decimal(str(round(float(t.target_pct or 0), 2))),
            )
        )
    await db.commit()
