"""Net-worth helpers: INR conversion and unlinked loan liabilities."""

from __future__ import annotations

from decimal import Decimal
from typing import Iterable

from api.services.fx import convert_to_inr


def inr_value_for_holding(holding, native_value: Decimal, rates: dict) -> tuple[Decimal, bool]:
    currency = getattr(holding, "currency", None) or "INR"
    return convert_to_inr(Decimal(str(native_value)), currency, rates)


def unlinked_loan_liability(loans: Iterable) -> Decimal:
    total = Decimal(0)
    for loan in loans:
        if not getattr(loan, "is_active", True):
            continue
        if getattr(loan, "holding_id", None) is not None:
            continue
        total += Decimal(str(getattr(loan, "outstanding_balance", 0) or 0))
    return total
