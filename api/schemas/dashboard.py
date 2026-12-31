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
    # Gross net worth (sum of holding valuations) vs. "your own" net worth with
    # counterparty money adjusted out: own = gross − held_for_others + owed_to_you.
    # net_worth_own is the headline; net_worth is kept equal to gross for compat.
    net_worth_gross: Decimal | None = None
    net_worth_own: Decimal | None = None
    counterparty_receivable: Decimal = Decimal(0)  # others owe me
    counterparty_payable: Decimal = Decimal(0)     # I hold for others
    total_investments: Decimal
    # Oldest valuation date among holdings feeding net_worth — the composite
    # cannot be fresher than its stalest included component.
    net_worth_as_of: str | None = None
    # Real sync timestamp (vs. net_worth_as_of's trading-day date) — for the
    # relative-time "Updated Xh ago" freshness label. Additive.
    net_worth_synced_at: str | None = None
    # True when at least one holding could not be converted to INR.
    fx_missing: bool = False
    unlinked_loan_liabilities: Decimal = Decimal(0)
