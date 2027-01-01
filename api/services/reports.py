"""Spending vs normal — trailing-baseline spend comparison for Reports.

Uses the same net-per-category refund convention as `/v1/spend/summary`
(api/schemas/spend.py): refunds are grouped into their effective category and
each category is clamped at zero, so the baseline reconciles with spend months.
"""

import calendar
from datetime import date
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
