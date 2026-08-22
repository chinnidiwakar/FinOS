from datetime import datetime
from decimal import Decimal
from uuid import UUID


from pydantic import BaseModel


class IngestEventRead(BaseModel):
    id: UUID
    channel: str
    person_id: UUID | None = None
    status: str
    sender: str | None = None
    subject: str | None = None
    raw_body: str | None = None
    bank: str | None = None
    last4: str | None = None
    amount: Decimal | None = None
    direction: str | None = None
    txn_ref: str | None = None
    error: str | None = None
    txn_id: UUID | None = None
    external_id: str | None = None
    received_at: datetime | None = None
    processed_at: datetime


class UnknownAccount(BaseModel):
    """
    An account detected in ingest failures that has no matching holding.
    Returned by GET /v1/ingest/unknown-accounts so the UI can prompt the user
    to add it.
    """
    bank: str                     # "kotak" | "hdfc" | "axis" | "icici"
    last4: str                    # last 4 digits of account/card
    account_kind: str             # "savings_account" | "credit_card"
    institution: str              # display name e.g. "Kotak Mahindra Bank"
    suggested_nickname: str       # e.g. "Kotak Savings ...3703"
    count: int                    # number of failed ingest attempts
    sample_amount: Decimal | None = None
    sample_direction: str | None = None
    last_seen: datetime
    sample_raw_body: str | None = None   # most-recent triggering SMS/email body
    sample_sender: str | None = None     # sender of the triggering message
    sample_subject: str | None = None    # email subject (None for SMS)


class SmsSenderRuleRead(BaseModel):
    model_config = {"from_attributes": True}
    id: UUID
    sender_pattern: str
    provider: str
    kind: str
    is_active: bool


class SmsSenderRuleCreate(BaseModel):
    sender_pattern: str
    provider: str
    kind: str  # "bank" | "wallet"


class SmsSenderRuleUpdate(BaseModel):
    is_active: bool


class UnsupportedSender(BaseModel):
    """Aggregated failure row — one entry per (channel, sender) pair."""
    channel: str
    sender: str
    count: int
    last_seen: datetime
    sample_subject: str | None = None
    sample_raw_body: str | None = None
    # Gap-detector fields (computed, not stored in DB)
    parser_candidate: bool = False
    classification: str = "noise"   # "unrouted" | "parser_drift" | "noise"
    txn_signal: str | None = None
