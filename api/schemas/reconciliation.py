from datetime import date
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel

DataQuality = str  # "verified" | "stale" | "missing"


class AccountReconciliation(BaseModel):
    holding_id: UUID
    nickname: str
    institution: str | None
    opening_balance: Decimal | None
    opening_as_of: date | None
    opening_quality: DataQuality
    closing_balance: Decimal | None
    closing_as_of: date | None
    closing_quality: DataQuality
    delta: Decimal | None  # None if either end's quality isn't usable


class SuspiciousTransfer(BaseModel):
    id: UUID
    txn_date: date
    description_raw: str
    amount: Decimal
    account_nickname: str


class ReconciliationSummary(BaseModel):
    period_from: date
    period_to: date
    income: Decimal
    spend: Decimal
    net_savings: Decimal
    investment_outflow: Decimal
    cc_payment_outflow: Decimal
    # Signed sum of "not my money" counterparty rows in the period — cash in/out
    # that is neither income nor spend but still moves the account balances.
    counterparty_net: Decimal = Decimal(0)
    expected_delta_cash: Decimal
    actual_delta_cash: Decimal | None
    is_partial: bool  # True if any account's opening/closing balance isn't "verified"
    residual: Decimal | None
    accounts: list[AccountReconciliation]
    suspicious_transfers: list[SuspiciousTransfer]
