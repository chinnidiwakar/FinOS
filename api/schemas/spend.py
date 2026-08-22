from datetime import date
from decimal import Decimal
from pydantic import BaseModel


class CategorySpend(BaseModel):
    category: str
    total: Decimal          # absolute value (positive)
    txn_count: int
    user_set_count: int     # how many have user_category set (confirmed)
    pct: float              # % of total spend
    prev_total: Decimal = Decimal(0)  # prior-month total (0 if none)


class DailySpend(BaseModel):
    day: date
    total: Decimal          # absolute value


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
