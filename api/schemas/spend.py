from collections.abc import Iterable, Mapping
from datetime import date
from decimal import Decimal
from pydantic import BaseModel


# ── Pure refund-aware aggregation helpers ─────────────────────────────────────
#
# Convention (single source of truth for spend/cashflow/budgets/dashboard):
#   * A category's raw net = sum(negative expense amounts) + sum(positive
#     refund amounts attributed to that category's effective category).
#   * A positive net (refunds exceed expenses in that category — e.g. a
#     no-purchase refund) is clamped to 0 and does NOT offset other categories.
#   * total_spend = max(0, -sum(min(0, raw_net) over categories)), which equals
#     sum(category totals) exactly, so categories always reconcile to total.
#   * Negative refund rows (txn_type=refund, amount<0 — a refund reversal) are
#     kept as spend: they're part of the negative-expense sum and excluded from
#     the positive-refund subtraction by the caller's amount>0 filter.
#   * Daily values use the same per-day net clamped at 0; a refund on a day
#     with no/lower expenses can therefore make sum(daily) differ from a
#     category's month total when refunds span days (documented limitation).

ZERO = Decimal("0")


def category_net_total(expense_total: Decimal, refund_total: Decimal) -> Decimal:
    """Non-negative spend for one category from negative expenses + positive refunds."""
    raw_net = Decimal(str(expense_total or 0)) + Decimal(str(refund_total or 0))
    return max(ZERO, -raw_net)


def raw_category_net(expense_total: Decimal, refund_total: Decimal) -> Decimal:
    return Decimal(str(expense_total or 0)) + Decimal(str(refund_total or 0))


def total_spend_from_raw_nets(raw_nets: Iterable[Decimal]) -> Decimal:
    """total_spend = max(0, -sum(min(0, raw_net))) — equals sum of category totals."""
    total = ZERO
    for raw in raw_nets:
        if raw < 0:
            total += -raw
    return total


def net_category_totals(
    expense_by_cat: Mapping[str, Decimal],
    refund_by_cat: Mapping[str, Decimal],
) -> dict[str, Decimal]:
    """Clamped per-category spend for every category present in either input."""
    keys = list(dict.fromkeys([*expense_by_cat.keys(), *refund_by_cat.keys()]))
    return {
        key: category_net_total(
            expense_by_cat.get(key, ZERO), refund_by_cat.get(key, ZERO)
        )
        for key in keys
    }


def total_spend_from_category_totals(category_totals: Mapping[str, Decimal]) -> Decimal:
    return sum((Decimal(str(v)) for v in category_totals.values()), ZERO)


def category_pct(category_total: Decimal, total_spend: Decimal) -> float:
    """Percentage of total spend; guaranteed 0..100 when totals reconcile."""
    if total_spend is None or total_spend <= 0:
        return 0.0
    return float(Decimal(str(category_total)) / Decimal(str(total_spend)) * 100)


def net_daily_spend(
    expense_by_day: Mapping[date, Decimal],
    refund_by_day: Mapping[date, Decimal],
) -> list[tuple[date, Decimal]]:
    """Per-day net spend clamped at 0, sorted by day (single-bucket helper)."""
    days = sorted({*expense_by_day.keys(), *refund_by_day.keys()})
    return [
        (
            day,
            category_net_total(
                expense_by_day.get(day, ZERO), refund_by_day.get(day, ZERO)
            ),
        )
        for day in days
    ]


def net_daily_spend_by_category(
    expense_by_day_cat: Mapping[tuple[date, str], Decimal],
    refund_by_day_cat: Mapping[tuple[date, str], Decimal],
) -> list[tuple[date, Decimal]]:
    """Net per (category, day) clamped at 0, summed per day, sorted by day.

    Groups refunds into their effective category before clamping, so a refund
    in category B doesn't offset a purchase in category A on the same day.
    """
    keys = {*expense_by_day_cat.keys(), *refund_by_day_cat.keys()}
    days = sorted({day for day, _cat in keys})
    out: list[tuple[date, Decimal]] = []
    for day in days:
        day_cats = {cat for d, cat in keys if d == day}
        day_total = sum(
            (
                category_net_total(
                    expense_by_day_cat.get((day, cat), ZERO),
                    refund_by_day_cat.get((day, cat), ZERO),
                )
                for cat in day_cats
            ),
            ZERO,
        )
        out.append((day, day_total))
    return out


class CategorySpend(BaseModel):
    category: str
    total: Decimal          # net spend, absolute value (positive, clamped at 0)
    txn_count: int
    user_set_count: int     # how many have user_category set (confirmed)
    pct: float              # % of total spend (0..100)
    prev_total: Decimal = Decimal(0)  # prior-month net total (0 if none)


class DailySpend(BaseModel):
    day: date
    total: Decimal          # net spend for the day, absolute value (clamped at 0)


class BreakdownRow(BaseModel):
    label: str
    total: Decimal          # absolute value
    txn_count: int


class SpendSummary(BaseModel):
    month: str              # "2026-04"
    total_spend: Decimal
    total_income: Decimal
    prev_total_spend: Decimal = Decimal(0)
    prev_total_income: Decimal = Decimal(0)
    daily_spend: list[DailySpend] = []
    prev_daily_spend: list[DailySpend] = []
    provisional_count: int = 0
    provisional_spend: Decimal = Decimal(0)
    uncategorized_count: int
    auto_cat_count: int     # category set by rules/LLM but not confirmed by user
    user_cat_count: int     # confirmed by user
    review_count: int = 0   # LLM-unsure OR uncategorized — matches the Review list exactly
    categories: list[CategorySpend]
    income_categories: list[CategorySpend]


class AllocationItem(BaseModel):
    type: str       # 'expense' | 'investment' | 'transfer' | 'cc_payment'
    label: str
    total: Decimal  # absolute value
    pct: float      # % of total_out (0 if excluded from total)
    txn_count: int
    excluded_from_total: bool = False  # cc_payment settles already-counted CC expenses


class CashflowSummary(BaseModel):
    month: str
    total_in: Decimal
    total_out: Decimal   # all outflows combined
    items: list[AllocationItem]
    note: str | None = None  # e.g. double-count warning


class RecurringTransaction(BaseModel):
    merchant: str
    kind: str               # 'MANDATE' | 'UPI' | 'CARD' | 'OTHER'
    cadence: str            # 'mandate' | 'monthly' | 'quarterly' | 'annual'
    confidence: str         # 'high' | 'medium'
    typical_amount: float
    amount_varies: bool
    months_seen: int
    occurrences: int
    last_seen: date
    next_expected: date | None
