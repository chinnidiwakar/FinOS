from datetime import date, datetime, time
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from api.models.transactions import TxnType


class TagBrief(BaseModel):
    model_config = {"from_attributes": True}

    id: UUID
    name: str
    color: str | None = None


class TransactionRead(BaseModel):
    model_config = {"from_attributes": True}
    id: UUID
    txn_date: date
    txn_time: time | None
    amount: Decimal
    fx_currency: str | None
    fx_amount: Decimal | None
    fx_inr_amount: Decimal | None
    txn_type: TxnType
    description_raw: str
    merchant_clean: str | None
    merchant_id: UUID | None = None
    txn_ref: str | None
    transfer_pair_id: UUID | None = None
    category: str | None
    user_category: str | None
    notes: str | None
    nature: str | None
    counterparty_id: UUID | None
    account_id: UUID
    source: str
    confidence: str
    is_pending: bool
    observation_count: int
    needs_review: bool
    tags: list[TagBrief] = Field(default_factory=list)
    recurring_series_id: UUID | None = None
    reconciled_at: datetime | None = None
    fx_rate: Decimal | None = None
    fee_amount: Decimal | None = None
    locked_fields: list[str] = Field(default_factory=list)


class PaginatedTransactions(BaseModel):
    items: list[TransactionRead]
    total: int
    page: int
    page_size: int


class CategoryUpdate(BaseModel):
    user_category: str
    # When the user sets category to "Transfer" or "Credit Card Payment",
    # automatically sync txn_type so analytics excludes it correctly.


class NoteUpdate(BaseModel):
    notes: str | None


class TransactionCreate(BaseModel):
    account_id: UUID
    txn_date: date
    amount: Decimal = Field(gt=0)
    direction: Literal["debit", "credit"] = "debit"
    description: str = Field(min_length=1, max_length=500)
    merchant: str | None = None
    category: str | None = None
    txn_type: TxnType = TxnType.standard
    notes: str | None = None
    counter_account_id: UUID | None = None
    fx_currency: str | None = Field(default=None, max_length=3)
    fx_amount: Decimal | None = Field(default=None, gt=0)
    fx_inr_amount: Decimal | None = Field(default=None, gt=0)
    fx_rate: Decimal | None = Field(default=None, gt=0)
    fee_amount: Decimal | None = Field(default=None, ge=0)


class TransactionUpdate(BaseModel):
    account_id: UUID | None = None
    txn_date: date | None = None
    amount: Decimal | None = Field(default=None, gt=0)
    direction: Literal["debit", "credit"] | None = None
    description: str | None = Field(default=None, min_length=1, max_length=500)
    merchant: str | None = None
    category: str | None = None
    txn_type: TxnType | None = None
    notes: str | None = None
    fx_currency: str | None = Field(default=None, max_length=3)
    fx_amount: Decimal | None = Field(default=None, gt=0)
    fx_inr_amount: Decimal | None = Field(default=None, gt=0)
    fx_rate: Decimal | None = Field(default=None, gt=0)
    fee_amount: Decimal | None = Field(default=None, ge=0)


class BulkUpdateRequest(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=200)
    user_category: str | None = None
    notes: str | None = None
    merchant: str | None = None
    tag_ids: list[UUID] | None = None
    tag_op: Literal["replace", "add", "remove"] = "replace"
    reconciled: bool | None = None


class ReconciledUpdate(BaseModel):
    reconciled: bool


class RecurringLinkRequest(BaseModel):
    cadence: Literal["monthly", "quarterly", "annual", "irregular"] = "monthly"


class BulkDeleteRequest(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=200)


class LinkTransferRequest(BaseModel):
    txn_id: UUID
    counter_txn_id: UUID


class UnlinkTransferRequest(BaseModel):
    txn_id: UUID


class NatureUpdate(BaseModel):
    """Tag a transaction as "not my money" (or clear it).

    Either pass a counterparty_id for an existing person, or counterparty_name to
    resolve/create one by name. nature=None clears the classification.
    """

    nature: str | None = None
    counterparty_id: UUID | None = None
    counterparty_name: str | None = None


# Maps user-facing category names → txn_type values that should be auto-set.
# These are the categories that drive analytics exclusion (see EXCLUDED_FROM_SPEND):
# money tagged with one of these must NOT be counted as spend/income.
CATEGORY_TO_TXN_TYPE: dict[str, TxnType] = {
    "Transfer":             TxnType.transfer,
    "Credit Card Payment":  TxnType.cc_payment,
    "Loan Payment":         TxnType.loan_payment,
    "Investments":          TxnType.investment,
    "Refund":               TxnType.refund,
}

# Categories that are deliberately ambiguous — they don't imply anything about
# whether the money is spend, so we keep whatever txn_type the ingest parser
# guessed rather than forcing it back to `standard`.
_AMBIGUOUS_CATEGORIES = {None, "Other"}


def resolve_txn_type(category: str | None, current: TxnType) -> TxnType:
    """Derive the analytics `txn_type` from a transaction's *effective* category.

    Single source of truth so the category a user sees can never disagree with
    the txn_type analytics filter on (the old bug: "Investments" stayed
    txn_type=standard and leaked into Expenses).

    - A category that maps to a structural type (Transfer / Credit Card Payment /
      Investments) always wins → keeps it out of spend/income.
    - Any other concrete spend category resets a stale structural type back to
      `standard` → fixes the "sticky txn_type" bug where a mis-tagged transfer
      stayed excluded from spend forever after being re-categorized.
    - Ambiguous/empty categories (None, "Other") preserve the ingest-time guess
      from the SMS/email/statement parser.
    """
    if category in CATEGORY_TO_TXN_TYPE:
        return CATEGORY_TO_TXN_TYPE[category]
    if category in _AMBIGUOUS_CATEGORIES:
        return current
    return TxnType.standard


class UploadResult(BaseModel):
    filename: str
    parser: str
    # Human-friendly parser label ("HDFC Savings — Delimited (.txt/.csv)");
    # None when the parser has no display_label (client falls back to `parser`).
    parser_label: str | None = None
    inserted: int
    skipped: int
    document_id: str | None = None
    vault_status: str | None = None
