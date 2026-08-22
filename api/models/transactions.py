import enum
import uuid
from datetime import date, datetime, time
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Date, DateTime, Enum, ForeignKey, Index, Numeric, String, Text, Time, func
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from api.core.database import Base

if TYPE_CHECKING:
    from api.models.holdings import Holding
    from api.models.persons import Person


class TxnType(str, enum.Enum):
    """
    Load-bearing enum. Analytics MUST filter out 'transfer' and 'cc_payment'
    or they will double-count. See CLAUDE.md §5.
    """

    standard = "standard"
    transfer = "transfer"
    cc_payment = "cc_payment"
    loan_payment = "loan_payment"
    refund = "refund"
    investment = "investment"


# Non-expense txn types that must be excluded from spend analytics
EXCLUDED_FROM_SPEND = frozenset({TxnType.transfer, TxnType.cc_payment, TxnType.investment})


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        Index("ix_transactions_person_date", "person_id", "txn_date"),
        Index("ix_transactions_account_id", "account_id"),
        Index("ix_transactions_txn_type", "txn_type"),
        Index("ix_transactions_category", "category"),
        Index("ix_transactions_merchant_clean", "merchant_clean"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("holdings.id"), nullable=False)
    person_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("persons.id"), nullable=False)
    txn_date: Mapped[date] = mapped_column(Date, nullable=False)
    # time-of-day, when known — only sms/email carry one; statements are date-only
    txn_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    txn_type: Mapped[TxnType] = mapped_column(
        Enum(TxnType, name="txn_type", create_type=False),  # created in migration
        nullable=False,
    )
    description_raw: Mapped[str] = mapped_column(Text, nullable=False)  # verbatim — never modify
    merchant_clean: Mapped[str | None] = mapped_column(String)
    merchant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("merchants.id"))
    # auto-categorization writes here; never overwrites user_category
    category: Mapped[str | None] = mapped_column(String)
    # manual override — sacred, never auto-overwrite
    user_category: Mapped[str | None] = mapped_column(String)
    subcategory: Mapped[str | None] = mapped_column(String)
    user_subcategory: Mapped[str | None] = mapped_column(String)
    notes: Mapped[str | None] = mapped_column(Text)
    # sha256(account_id|txn_date|amount|description_raw) — idempotent re-ingestion
    source_row_hash: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    is_pending: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # "statement" | "sms" | "email" — where this transaction was first ingested from
    source: Mapped[str] = mapped_column(String, nullable=False, default="statement")
    # UPI / NEFT / IMPS reference number extracted from SMS/email — used for cross-source dedup
    txn_ref: Mapped[str | None] = mapped_column(String, nullable=True)
    # lifecycle: 'provisional' (SMS-only) | 'confirmed' (statement-backed) | 'manual'
    confidence: Mapped[str] = mapped_column(String, nullable=False, default="confirmed")
    # how many sources back this canonical transaction (SMS + statement = 2)
    observation_count: Mapped[int] = mapped_column(nullable=False, default=1)
    # set True by LLM when it wasn't confident; cleared when user sets user_category
    needs_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    account: Mapped["Holding"] = relationship("Holding", back_populates="transactions")
    person: Mapped["Person"] = relationship("Person", back_populates="transactions")
    merchant: Mapped["Merchant | None"] = relationship("Merchant")
    splits: Mapped[list["TransactionSplit"]] = relationship("TransactionSplit", back_populates="transaction", lazy="select")


class TransactionSplit(Base):
    """Splits one transaction across multiple categories (e.g. Amazon order = groceries + electronics)."""

    __tablename__ = "transaction_splits"
    __table_args__ = (Index("ix_transaction_splits_transaction_id", "transaction_id"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    transaction_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("transactions.id"), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    category: Mapped[str] = mapped_column(String, nullable=False)
    subcategory: Mapped[str | None] = mapped_column(String)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    transaction: Mapped["Transaction"] = relationship("Transaction", back_populates="splits")


class Merchant(Base):
    __tablename__ = "merchants"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    canonical_name: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    default_category: Mapped[str | None] = mapped_column(String)
    default_subcategory: Mapped[str | None] = mapped_column(String)
    aliases: Mapped[list[str]] = mapped_column(ARRAY(String), nullable=False, default=list)
    logo_url: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class CategoryRule(Base):
    __tablename__ = "category_rules"
    __table_args__ = (
        Index("ix_category_rules_priority", "priority"),
        Index("ix_category_rules_is_active", "is_active"),
        Index("ix_category_rules_person_id", "person_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # NULL = global seed rule (the shipped catalog); set = a personal rule
    # (user-added or auto-learned from that person's corrections). See
    # migration 0022 — this unblocks learning without one person's rule
    # silently applying to everyone else.
    person_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("persons.id"))
    source: Mapped[str] = mapped_column(String, nullable=False, default="seed")  # 'seed' | 'user' | 'learned'
    pattern: Mapped[str] = mapped_column(Text, nullable=False)
    pattern_type: Mapped[str] = mapped_column(String, nullable=False)  # 'regex' | 'contains' | 'exact'
    merchant_clean: Mapped[str | None] = mapped_column(String)
    category: Mapped[str] = mapped_column(String, nullable=False)
    subcategory: Mapped[str | None] = mapped_column(String)
    priority: Mapped[int] = mapped_column(nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Bumped by the rule engine on every match — surfaces a rule that has
    # silently stopped matching anything (e.g. a typo'd pattern) instead of
    # failing invisibly forever. See scripts/validate_data.py::check_dead_category_rules.
    hit_count: Mapped[int] = mapped_column(nullable=False, default=0)
    last_matched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
