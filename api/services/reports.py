"""Spending vs normal — trailing-baseline spend comparison for Reports.

Uses the same net-per-category refund convention as `/v1/spend/summary`
(api/schemas/spend.py): refunds are grouped into their effective category and
each category is clamped at zero, so the baseline reconciles with spend months.
"""

import calendar
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.transactions import Transaction, TxnType
from api.schemas.reports import CategoryVsNormal, SpendingVsNormal
from api.schemas.spend import ZERO, net_category_totals, total_spend_from_raw_nets

_EXCLUDED = [TxnType.transfer, TxnType.cc_payment, TxnType.investment]
_EFFECTIVE_CAT = func.coalesce(Transaction.user_category, Transaction.category)
MIN_WINDOW = 1
MAX_WINDOW = 6
DEFAULT_WINDOW = 3


def parse_month(month: str) -> tuple[date, date]:
    """Return (first_day, last_day) for a YYYY-MM key; raises ValueError."""
    try:
        if len(month) != 7 or month[4] != "-":
            raise ValueError
        year, mo = int(month[:4]), int(month[5:7])
        if not (1 <= mo <= 12):
            raise ValueError
        return date(year, mo, 1), date(year, mo, calendar.monthrange(year, mo)[1])
    except (ValueError, TypeError):
        raise ValueError(f"month must be YYYY-MM (got {month!r})")


def shift_month_key(month: str, delta: int) -> str:
    year, mo = int(month[:4]), int(month[5:7])
    total = year * 12 + (mo - 1) + delta
    return f"{total // 12}-{total % 12 + 1:02d}"


def pct_delta(current: Decimal, baseline: Decimal) -> float | None:
    if baseline is None or baseline <= 0:
        return None
    return round(float((current - baseline) / baseline * 100), 1)


def direction_for(delta_pct: float | None) -> str:
    if delta_pct is None or abs(delta_pct) < 0.5:
        return "flat"
    return "up" if delta_pct > 0 else "down"


async def _month_category_totals(
    db: AsyncSession, person_id: UUID, month: str
) -> tuple[dict[str, Decimal], Decimal]:
    start, end = parse_month(month)
    expense_rows = (
        await db.execute(
            select(
                _EFFECTIVE_CAT.label("category"),
                func.sum(Transaction.amount).label("total"),
            )
            .where(Transaction.person_id == person_id)
            .where(Transaction.txn_type.notin_(_EXCLUDED))
            .where(Transaction.nature.is_(None))
            .where(Transaction.txn_date >= start)
            .where(Transaction.txn_date <= end)
            .where(Transaction.amount < 0)
            .group_by(_EFFECTIVE_CAT)
        )
    ).all()
    refund_rows = (
        await db.execute(
            select(
                _EFFECTIVE_CAT.label("category"),
                func.sum(Transaction.amount).label("total"),
            )
            .where(Transaction.person_id == person_id)
            .where(Transaction.txn_type == TxnType.refund)
            .where(Transaction.nature.is_(None))
            .where(Transaction.txn_date >= start)
            .where(Transaction.txn_date <= end)
            .where(Transaction.amount > 0)
            .group_by(_EFFECTIVE_CAT)
        )
    ).all()
    expense_by_cat = {
        (r.category or "Uncategorized"): Decimal(str(r.total or 0))
        for r in expense_rows
    }
    refund_by_cat = {
        (r.category or "Uncategorized"): Decimal(str(r.total or 0))
        for r in refund_rows
    }
    totals = net_category_totals(expense_by_cat, refund_by_cat)
    total = total_spend_from_raw_nets(
        expense_by_cat.get(k, ZERO) + refund_by_cat.get(k, ZERO) for k in totals
    )
    return totals, total


async def spending_vs_normal(
    db: AsyncSession, person_id: UUID, month: str, window: int = DEFAULT_WINDOW
) -> SpendingVsNormal:
    window = max(MIN_WINDOW, min(MAX_WINDOW, int(window)))
    parse_month(month)  # validate eagerly (route maps ValueError to 422)

    current_cats, current_total = await _month_category_totals(db, person_id, month)
    prior_cats, prior_total = await _month_category_totals(
        db, person_id, shift_month_key(month, -1)
    )

    included_months: list[str] = []
    month_totals: list[Decimal] = []
    window_cats: dict[str, dict[str, Decimal]] = {}
    for offset in range(1, window + 1):
        key = shift_month_key(month, -offset)
        cats, total = await _month_category_totals(db, person_id, key)
        # Months with no spending are not baseline observations.
        if total <= 0 and not any(v > 0 for v in cats.values()):
            continue
        included_months.append(key)
        month_totals.append(total)
        for cat, val in cats.items():
            window_cats.setdefault(cat, {})[key] = val

    normal_count = len(included_months)
    if normal_count:
        normal_total = (sum(month_totals, ZERO) / normal_count).quantize(Decimal("0.01"))
    else:
        normal_total = ZERO

    all_cats = sorted({*current_cats.keys(), *prior_cats.keys(), *window_cats.keys()})
    rows: list[CategoryVsNormal] = []
    for cat in all_cats:
        cur = current_cats.get(cat, ZERO)
        pri = prior_cats.get(cat, ZERO)
        if normal_count:
            cat_sum = sum(
                (window_cats.get(cat, {}).get(m, ZERO) for m in included_months), ZERO
            )
            normal_cat = (cat_sum / normal_count).quantize(Decimal("0.01"))
        else:
            normal_cat = ZERO
        delta_normal = pct_delta(cur, normal_cat)
        rows.append(
            CategoryVsNormal(
                category=cat,
                current=cur,
                prior=pri,
                normal=normal_cat,
                delta_vs_prior_pct=pct_delta(cur, pri),
                delta_vs_normal_pct=delta_normal,
                direction=direction_for(delta_normal),
            )
        )
    rows.sort(key=lambda r: (-r.current, -r.normal, r.category))

    if normal_count:
        note = (
            f"Normal is the mean of {normal_count} prior month(s): "
            f"{', '.join(included_months)}."
        )
        if normal_count < window:
            note += f" Only {normal_count} of {window} window months had spending."
    else:
        note = "No prior months with spending yet — normal comparison is not available."

    return SpendingVsNormal(
        month=month,
        window=window,
        current_total=current_total,
        prior_total=prior_total,
        normal_total=normal_total,
        normal_months=included_months,
        categories=rows,
        coverage_note=note,
    )


# ── Reports v2: overview, monthly comparison/trend, snapshots ────────────────

_INCOME_EXCLUDED = [TxnType.transfer, TxnType.cc_payment, TxnType.investment, TxnType.refund]


async def _range_category_totals(
    db: AsyncSession, person_id: UUID, start: date, end: date
) -> tuple[dict[str, Decimal], Decimal]:
    expense_rows = (
        await db.execute(
            select(
                _EFFECTIVE_CAT.label("category"),
                func.sum(Transaction.amount).label("total"),
            )
            .where(Transaction.person_id == person_id)
            .where(Transaction.txn_type.notin_(_EXCLUDED))
            .where(Transaction.nature.is_(None))
            .where(Transaction.txn_date >= start)
            .where(Transaction.txn_date <= end)
            .where(Transaction.amount < 0)
            .group_by(_EFFECTIVE_CAT)
        )
    ).all()
    refund_rows = (
        await db.execute(
            select(
                _EFFECTIVE_CAT.label("category"),
                func.sum(Transaction.amount).label("total"),
            )
            .where(Transaction.person_id == person_id)
            .where(Transaction.txn_type == TxnType.refund)
            .where(Transaction.nature.is_(None))
            .where(Transaction.txn_date >= start)
            .where(Transaction.txn_date <= end)
            .where(Transaction.amount > 0)
            .group_by(_EFFECTIVE_CAT)
        )
    ).all()
    expense_by_cat = {
        (r.category or "Uncategorized"): Decimal(str(r.total or 0))
        for r in expense_rows
    }
    refund_by_cat = {
        (r.category or "Uncategorized"): Decimal(str(r.total or 0))
        for r in refund_rows
    }
    totals = net_category_totals(expense_by_cat, refund_by_cat)
    total = total_spend_from_raw_nets(
        expense_by_cat.get(k, ZERO) + refund_by_cat.get(k, ZERO) for k in totals
    )
    return totals, total


async def _range_income(
    db: AsyncSession, person_id: UUID, start: date, end: date
) -> Decimal:
    row = (
        await db.execute(
            select(func.sum(Transaction.amount))
            .where(Transaction.person_id == person_id)
            .where(Transaction.txn_type.notin_(_INCOME_EXCLUDED))
            .where(Transaction.nature.is_(None))
            .where(Transaction.txn_date >= start)
            .where(Transaction.txn_date <= end)
            .where(Transaction.amount > 0)
        )
    ).scalar()
    return Decimal(str(row or 0)).quantize(Decimal("0.01"))


async def _top_merchants(
    db: AsyncSession, person_id: UUID, start: date, end: date, limit: int = 5
) -> list[tuple[str, Decimal, int]]:
    merchant_expr = func.coalesce(Transaction.merchant_clean, func.left(Transaction.description_raw, 48))
    rows = (
        await db.execute(
            select(
                merchant_expr.label("merchant"),
                func.sum(-Transaction.amount).label("total"),
                func.count(Transaction.id).label("cnt"),
            )
            .where(Transaction.person_id == person_id)
            .where(Transaction.txn_type.notin_(_EXCLUDED))
            .where(Transaction.nature.is_(None))
            .where(Transaction.txn_date >= start)
            .where(Transaction.txn_date <= end)
            .where(Transaction.amount < 0)
            .group_by(merchant_expr)
            .order_by(func.sum(-Transaction.amount).desc())
            .limit(limit)
        )
    ).all()
    return [
        (str(r.merchant or "Unknown"), Decimal(str(r.total or 0)).quantize(Decimal("0.01")), int(r.cnt))
        for r in rows
    ]


def _category_deltas(
    current: dict[str, Decimal], previous: dict[str, Decimal]
) -> list[dict]:
    cats = set(current) | set(previous)
    rows = []
    for cat in cats:
        cur = current.get(cat, ZERO)
        prev = previous.get(cat, ZERO)
        if cur == 0 and prev == 0:
            continue
        rows.append(
            {
                "category": cat,
                "current": cur,
                "previous": prev,
                "delta": cur - prev,
                "delta_pct": pct_delta(cur, prev),
            }
        )
    rows.sort(key=lambda r: (-abs(r["delta"]), r["category"]))
    return rows


async def _net_worth(db: AsyncSession, person_id: UUID) -> Decimal:
    from api.models.holdings import Holding, HoldingValuation

    holdings = (
        await db.execute(
            select(Holding).where(Holding.person_id == person_id, Holding.is_active.is_(True))
        )
    ).scalars().all()
    total = Decimal("0.00")
    for holding in holdings:
        value = (
            await db.execute(
                select(HoldingValuation.value)
                .where(HoldingValuation.holding_id == holding.id)
                .order_by(HoldingValuation.as_of_date.desc())
                .limit(1)
            )
        ).scalar()
        if value is None:
            continue
        val = Decimal(str(value))
        total += val if holding.is_asset else -val
    return total.quantize(Decimal("0.01"))


async def monthly_overview(
    db: AsyncSession, person_id: UUID, from_date: date, to_date: date
) -> dict:
    if to_date < from_date:
        raise ValueError("to_date must be on or after from_date")
    span = (to_date - from_date).days + 1
    prev_to = from_date - timedelta(days=1)
    prev_from = prev_to - timedelta(days=span - 1)

    current_cats, expense = await _range_category_totals(db, person_id, from_date, to_date)
    income = await _range_income(db, person_id, from_date, to_date)
    prev_cats, prev_expense = await _range_category_totals(db, person_id, prev_from, prev_to)
    prev_income = await _range_income(db, person_id, prev_from, prev_to)
    net = (income - expense).quantize(Decimal("0.01"))
    prev_net = (prev_income - prev_expense).quantize(Decimal("0.01"))
    savings_rate = round(float(net / income * 100), 1) if income > 0 else None
    merchants = await _top_merchants(db, person_id, from_date, to_date)
    return {
        "from_date": from_date,
        "to_date": to_date,
        "income": income,
        "expense": expense,
        "net": net,
        "savings_rate": savings_rate,
        "previous_income": prev_income,
        "previous_expense": prev_expense,
        "previous_net": prev_net,
        "categories": _category_deltas(current_cats, prev_cats),
        "top_merchants": [
            {"merchant": m, "total": t, "count": c} for m, t, c in merchants
        ],
    }


async def monthly_comparison(db: AsyncSession, person_id: UUID, month: str) -> dict:
    parse_month(month)
    prev_month = shift_month_key(month, -1)
    start, end = parse_month(month)
    p_start, p_end = parse_month(prev_month)
    current_cats, expense = await _range_category_totals(db, person_id, start, end)
    income = await _range_income(db, person_id, start, end)
    prev_cats, prev_expense = await _range_category_totals(db, person_id, p_start, p_end)
    prev_income = await _range_income(db, person_id, p_start, p_end)
    net = (income - expense).quantize(Decimal("0.01"))
    prev_net = (prev_income - prev_expense).quantize(Decimal("0.01"))
    savings_rate = round(float(net / income * 100), 1) if income > 0 else None
    merchants = await _top_merchants(db, person_id, start, end)
    return {
        "month": month,
        "previous_month": prev_month,
        "income": income,
        "expense": expense,
        "net": net,
        "savings_rate": savings_rate,
        "previous_income": prev_income,
        "previous_expense": prev_expense,
        "previous_net": prev_net,
        "categories": _category_deltas(current_cats, prev_cats),
        "top_merchants": [
            {"merchant": m, "total": t, "count": c} for m, t, c in merchants
        ],
    }


async def monthly_trend(
    db: AsyncSession, person_id: UUID, months: int = 12, end_month: str | None = None
) -> list[dict]:
    months = max(1, min(36, int(months)))
    if end_month:
        parse_month(end_month)
        anchor = end_month
    else:
        today = date.today()
        anchor = f"{today.year}-{today.month:02d}"
    keys = [shift_month_key(anchor, -(months - 1 - i)) for i in range(months)]
    out: list[dict] = []
    for key in keys:
        start, end = parse_month(key)
        cats, expense = await _range_category_totals(db, person_id, start, end)
        income = await _range_income(db, person_id, start, end)
        net = (income - expense).quantize(Decimal("0.01"))
        out.append(
            {
                "month": key,
                "income": income,
                "expense": expense,
                "net": net,
                "savings_rate": round(float(net / income * 100), 1) if income > 0 else None,
            }
        )
    return out


async def refresh_monthly_snapshot(
    db: AsyncSession, person_id: UUID, month: str, *, refresh: bool = False
) -> "object":
    from api.models.planning import MonthlySnapshot

    parse_month(month)
    existing = (
        await db.execute(
            select(MonthlySnapshot).where(
                MonthlySnapshot.person_id == person_id, MonthlySnapshot.month == month
            )
        )
    ).scalar_one_or_none()
    if existing is not None and not refresh:
        return existing
    data = await monthly_comparison(db, person_id, month)
    net_worth = await _net_worth(db, person_id)
    payload = {
        "previous_month": data["previous_month"],
        "previous_income": str(data["previous_income"]),
        "previous_expense": str(data["previous_expense"]),
        "categories": [
            {
                "category": c["category"],
                "current": str(c["current"]),
                "previous": str(c["previous"]),
                "delta_pct": c["delta_pct"],
            }
            for c in data["categories"][:20]
        ],
        "top_merchants": [
            {"merchant": m["merchant"], "total": str(m["total"])} for m in data["top_merchants"]
        ],
    }
    if existing is None:
        existing = MonthlySnapshot(
            person_id=person_id,
            month=month,
            income=data["income"],
            expense=data["expense"],
            net=data["net"],
            savings_rate=data["savings_rate"],
            net_worth=net_worth,
            payload=payload,
        )
        db.add(existing)
    else:
        existing.income = data["income"]
        existing.expense = data["expense"]
        existing.net = data["net"]
        existing.savings_rate = data["savings_rate"]
        existing.net_worth = net_worth
        existing.payload = payload
    await db.commit()
    await db.refresh(existing)
    return existing
