from decimal import Decimal
from pydantic import BaseModel
from api.schemas.transactions import TransactionRead
from api.schemas.holdings import HoldingRead


class MonthlySpend(BaseModel):
    month: str        # "2026-04"
    total: Decimal    # spend that month (absolute value)
    income: Decimal = Decimal(0)  # credits that month (same exclusions as /spend)
    txn_count: int    # number of spend transactions


class DashboardSummary(BaseModel):
    monthly_spend: list[MonthlySpend]   # last 12 months
    recent_transactions: list[TransactionRead]
    total_transactions: int
    accounts: list[HoldingRead]
    # True net worth across every active holding (bank accounts + all investment
    # types), not just `accounts` (which stays ACCOUNT_TYPES-only for the
    # per-account list rendering).
    net_worth: Decimal
    total_investments: Decimal
    # Most recent valuation date among all holdings feeding net_worth — lets
    # the UI flag the figure as stale if nothing has synced in a while.
    net_worth_as_of: str | None = None
    # Real sync timestamp (vs. net_worth_as_of's trading-day date) — for the
    # relative-time "Updated Xh ago" freshness label. Additive.
    net_worth_synced_at: str | None = None
