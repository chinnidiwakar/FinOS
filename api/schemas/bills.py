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
    bill_type: str = "bill"
    snoozed_until: date | None = None
    is_snoozed: bool = False
    installment_no: int | None = None
    installment_total: int | None = None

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
    bill_type: str = "bill"
    installment_no: int | None = None
    installment_total: int | None = None


class BillPatch(BaseModel):
    status: str | None = None       # "paid" | "dismissed" | "open" | "skipped"
    kind: str | None = None         # "cc_statement" | "utility" | "subscription" | "rent" | "other"
    category: str | None = None     # "credit_card" | "electricity" | "gas" | "wifi" | "mobile" | "subscription" | "rent" | "other"
    bill_type: str | None = None
    snoozed_until: date | None = None
    installment_no: int | None = None
    installment_total: int | None = None


class BillDigestRead(BaseModel):
    text: str | None = None         # None if nothing notable today or no LLM key configured


class PaymentCandidateRead(BaseModel):
    txn_id: UUID
    txn_date: date
    amount: Decimal
    description: str
    confidence: str                 # high | medium | low
    reason: str


class ConfirmBillPaymentRequest(BaseModel):
    txn_id: UUID


class RejectBillPaymentRequest(BaseModel):
    txn_id: UUID


class BillAnomalyRead(BaseModel):
    bill_id: UUID
    biller: str
    due_date: date
    amount_due: Decimal
    pct_over: float


class PriceHistoryEntry(BaseModel):
    bill_id: UUID
    due_date: date
    amount_due: Decimal
    status: str
    paid_at: datetime | None = None
    delta_pct: float | None = None  # change vs the previous occurrence in the series


class CalendarEventRead(BaseModel):
    date: date
    type: str                       # bill | paycheck
    bill_id: UUID | None = None
    paycheck_id: UUID | None = None
    title: str
    amount: Decimal
    status: str
    bill_type: str = "bill"
    installment_no: int | None = None
    installment_total: int | None = None
    account_id: UUID | None = None
