from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path


@dataclass
class ParsedTxn:
    txn_date: date
    amount: Decimal        # Positive = credit/inflow, Negative = debit/outflow
    description_raw: str   # Verbatim — never modify
    balance: Decimal | None = None
    reference: str | None = None
    extra: dict = field(default_factory=dict)


@dataclass
class StatementSummary:
    """
    High-level summary extracted from a CC or bank statement.
    Used to create a bill/reminder record in the bills table.
    """
    total_due: Decimal
    min_due: Decimal | None
    due_date: date                 # when payment is owed — for the bill reminder, NOT a valuation date
    statement_period: str          # e.g. "May 3, 2026 to June 2, 2026"
    statement_date: date | None = None  # billing-period end date — the balance is "as of" this date
    last4: str | None = None       # card/account last-4 if extractable from the PDF


@dataclass
class BalanceSnapshot:
    """Point-in-time account balance alert (updates holding_valuations, no txn row)."""
    bank: str
    account_last4: str
    as_of_date: date
    balance: Decimal
    account_kind: str = "savings"


class BaseParser(ABC):
    bank_name: str | None = None  # Override in subclasses to populate bill.biller
    account_type: str | None = None  # "credit_card" | "savings_account" | None
    # Human-friendly name shown in upload results ("HDFC Savings — Delimited").
    # Falls back to the class name when unset.
    display_label: str | None = None

    def __init__(self, password: str | None = None) -> None:
        self._password = password  # for encrypted files (PDF/XLSX); None means parser-derived

    @classmethod
    @abstractmethod
    def detect(cls, file: Path, *, password: str | None = None) -> bool:
        """Return True if this parser can handle the given file."""

    @abstractmethod
    def parse(self, file: Path) -> list[ParsedTxn]:
        """Parse the file and return transactions. Uses self._password if set."""

    def statement_balance(self, file: Path) -> tuple[Decimal, date] | None:
        """
        Return (outstanding_balance, as_of_date) for statements that carry
        a statement-level balance (e.g. CC total due, FD maturity value).
        Returns None for parsers that don't have this data (default).
        """
        return None

    def statement_summary(self, file: Path) -> "StatementSummary | None":
        """
        Return a StatementSummary for CC/bank statements that carry billing
        summary data (total due, min due, due date, period).
        Returns None by default — only CC PDF parsers implement this.
        """
        return None
