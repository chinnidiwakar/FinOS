from datetime import date
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field


class TransferLeg(BaseModel):
    id: UUID
    txn_date: date
    amount: Decimal
    description_raw: str
    merchant_clean: str | None = None
    fee_amount: Decimal | None = None
    account_id: UUID
    account_label: str
    txn_type: str
    category: str | None = None
    user_category: str | None = None


class TransferMatchRead(BaseModel):
    debit: TransferLeg
    credit: TransferLeg
    confidence: str  # high | medium | low
    reason: str
    amount_diff: Decimal
    date_diff_days: int
    suggested_kind: str  # funds_movement | cc_payment | investment_contribution | loan_payment


class ConfirmTransferMatchRequest(BaseModel):
    debit_id: UUID
    credit_id: UUID
    kind: str | None = None
    fee_amount: Decimal | None = Field(default=None, ge=0)


class ConfirmTransferMatchResponse(BaseModel):
    ok: bool
    transfer_pair_id: UUID


class RejectTransferMatchRequest(BaseModel):
    txn_a_id: UUID
    txn_b_id: UUID
