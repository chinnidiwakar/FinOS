from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel


class BillRead(BaseModel):
    id: UUID
    kind: str                       # "cc_statement" | "utility" | "subscription" | "rent" | "other"
    category: str | None = None     # "credit_card" | "electricity" | "gas" | "wifi" | "mobile" | "subscription" | "rent" | "other" | None
    biller: str
    account_id: UUID | None = None
    amount_due: Decimal
    min_due: Decimal | None = None
    due_date: date
    statement_period: str | None = None
    status: str                     # persisted: "open" | "paid" | "dismissed"
    display_status: str             # derived: "overdue" | "due_soon" | "upcoming" | "paid" | "dismissed"
    days_until_due: int             # negative if overdue
    source: str
    paid_txn_id: UUID | None = None
    paid_at: datetime | None = None
    # Only meaningful when status="paid": "bank_transaction" (matched to a real
    # debit by reconcile_bills), "amazon_pay" (settled directly from Amazon
    # Pay's own Bharat Connect confirmation, settle_bill_by_account — no bank
    # txn to link), or "manual" (user clicked "Paid"). None otherwise.
    paid_via: str | None = None
    # Last time this row was touched by the bills job (materialize/reconcile)
    # or a user action — lets the UI show how fresh this bill's state is.
    updated_at: datetime

    model_config = {"from_attributes": True}


class BillsSummary(BaseModel):
    open_count: int
    overdue_count: int
    due_soon_count: int             # due within DUE_SOON_DAYS
    overdue_total: Decimal
    due_soon_total: Decimal


class BillCreate(BaseModel):
    kind: str = "utility"
    category: str | None = None
    biller: str
    amount_due: Decimal
    min_due: Decimal | None = None
    due_date: date
    account_id: UUID | None = None
    statement_period: str | None = None


class BillPatch(BaseModel):
    status: str | None = None       # "paid" | "dismissed" | "open"
    kind: str | None = None         # "cc_statement" | "utility" | "subscription" | "rent" | "other"
    category: str | None = None     # "credit_card" | "electricity" | "gas" | "wifi" | "mobile" | "subscription" | "rent" | "other"


class BillDigestRead(BaseModel):
    text: str | None = None         # None if nothing notable today or no LLM key configured
