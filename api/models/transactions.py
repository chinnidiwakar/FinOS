import enum
import uuid
from datetime import date, datetime, time
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Date, DateTime, Enum, ForeignKey, Index, Integer, Numeric, String, Text, Time, UniqueConstraint, event, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from api.core.database import Base

if TYPE_CHECKING:
    from api.models.counterparties import Counterparty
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


class MoneyNature(str, enum.Enum):
    """What a "not my money" transaction is, independent of its category.

    A non-null `nature` means the row must be excluded from income/expense
    analytics AND adjusted out of "my" net worth — the money either belongs to
    someone else (payable) or is owed to me (receivable). See
    api/routes/v1/counterparties.py for the derived balances.

    Side mapping is what makes balances derivable from the signed amount alone:
      receivable: outflow (amount<0) increases what they owe me, inflow reduces it
      payable:    inflow (amount>0) increases what I hold for them, outflow reduces it
    """

    lending = "lending"              # I lent money           -> they owe me
    reimbursement = "reimbursement"  # I paid on their behalf -> they owe me
    custody = "custody"              # I hold their money     -> I owe them
    borrowing = "borrowing"          # I borrowed money       -> I owe them
    pass_through = "pass_through"    # routed through me      -> I owe them until forwarded


# Natures whose balance lands on the asset side (they owe me).
RECEIVABLE_NATURES = frozenset({MoneyNature.lending, MoneyNature.reimbursement})
# Natures whose balance lands on the liability side (I hold / owe them).
PAYABLE_NATURES = frozenset({MoneyNature.custody, MoneyNature.borrowing, MoneyNature.pass_through})

VALID_NATURES = frozenset(n.value for n in MoneyNature)

# Human labels written to user_category when a nature is set (display only —
# deliberately NOT added to STANDARD_CATEGORIES so nobody can pick them from the
# normal category list without the nature toggle and silently get miscounted).
NATURE_CATEGORY_LABELS = {
    MoneyNature.lending: "Lending",
    MoneyNature.reimbursement: "Reimbursement",
    MoneyNature.custody: "Held for Others",
    MoneyNature.borrowing: "Borrowing",
    MoneyNature.pass_through: "Pass-through",
}


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        Index("ix_transactions_person_date", "person_id", "txn_date"),
        Index("ix_transactions_account_id", "account_id"),
        Index("ix_transactions_txn_type", "txn_type"),
        Index("ix_transactions_category", "category"),
        Index("ix_transactions_merchant_clean", "merchant_clean"),
        Index("ix_transactions_merchant_match_key", "merchant_match_key"),
        Index("ix_transactions_counterparty_id", "counterparty_id"),
        Index("ix_transactions_nature", "nature"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("holdings.id"), nullable=False)
    person_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("persons.id"), nullable=False)
    txn_date: Mapped[date] = mapped_column(Date, nullable=False)
    # time-of-day, when known — only sms/email carry one; statements are date-only
    txn_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    # Foreign-currency card alert: the original value. NULL for ordinary INR
    # rows. `amount` stays the INR figure (0 until the statement settles it,
    # at which point fx_inr_amount records the settled value).
    fx_currency: Mapped[str | None] = mapped_column(String(3))
    fx_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    fx_inr_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    txn_type: Mapped[TxnType] = mapped_column(
        Enum(TxnType, name="txn_type", create_type=False),  # created in migration
        nullable=False,
    )
    description_raw: Mapped[str] = mapped_column(Text, nullable=False)  # verbatim — never modify
    merchant_clean: Mapped[str | None] = mapped_column(String)
    # lowercase collapsed merchant_clean, else description_raw — historical exact match
    merchant_match_key: Mapped[str | None] = mapped_column(String)
    merchant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("merchants.id", ondelete="SET NULL")
    )
    # auto-categorization writes here; never overwrites user_category
    category: Mapped[str | None] = mapped_column(String)
    # manual override — sacred, never auto-overwrite
    user_category: Mapped[str | None] = mapped_column(String)
    subcategory: Mapped[str | None] = mapped_column(String)
    user_subcategory: Mapped[str | None] = mapped_column(String)
    notes: Mapped[str | None] = mapped_column(Text)
    # "Not my money" tagging — see MoneyNature. NULL on ordinary income/expense
    # rows; when set, the row is excluded from spend/income analytics and
    # adjusted out of net worth under its counterparty.
    nature: Mapped[str | None] = mapped_column(String)
    counterparty_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("counterparties.id", ondelete="SET NULL")
    )
    # sha256(account_id|txn_date|amount|description_raw) — idempotent re-ingestion
    source_row_hash: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    is_pending: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # "statement" | "sms" | "email" — where this transaction was first ingested from
    source: Mapped[str] = mapped_column(String, nullable=False, default="statement")
    # UPI / NEFT / IMPS reference number extracted from SMS/email — used for cross-source dedup
    txn_ref: Mapped[str | None] = mapped_column(String, nullable=True)
    # Shared id for two existing ledger rows linked as a transfer. Kept separate
    # from txn_ref so a UPI/NEFT reference is never overwritten by pairing.
    transfer_pair_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    # lifecycle: 'provisional' (incomplete, e.g. unsettled forex) | 'confirmed' | 'manual'
    confidence: Mapped[str] = mapped_column(String, nullable=False, default="confirmed")
    # how many sources back this canonical transaction (SMS + statement = 2)
    observation_count: Mapped[int] = mapped_column(nullable=False, default=1)
    # set True by LLM when it wasn't confident; cleared when user sets user_category
    needs_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # v2 transaction extras (migration 0051)
    recurring_series_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("recurring_series.id", ondelete="SET NULL")
    )
    reconciled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fx_rate: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    fee_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    # Fields a user has edited by hand; matcher merges must never overwrite them.
    locked_fields: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    account: Mapped["Holding"] = relationship("Holding", back_populates="transactions")
    person: Mapped["Person"] = relationship("Person", back_populates="transactions")
    merchant: Mapped["Merchant | None"] = relationship("Merchant")
    counterparty: Mapped["Counterparty | None"] = relationship("Counterparty", foreign_keys=[counterparty_id])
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
    # NULL = shared seed catalog. Set = a merchant this person added.
    person_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("persons.id", ondelete="CASCADE"), nullable=True
    )
    canonical_name: Mapped[str] = mapped_column(String, nullable=False)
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
    amount_min: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    amount_max: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    amount_exact: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    priority: Mapped[int] = mapped_column(nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Bumped by the rule engine on every match — surfaces a rule that has
    # silently stopped matching anything (e.g. a typo'd pattern) instead of
    # failing invisibly forever. See scripts/validate_data.py::check_dead_category_rules.
    hit_count: Mapped[int] = mapped_column(nullable=False, default=0)
    last_matched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # Rules v2: structured condition tree + ordered actions. Legacy pattern/
    # pattern_type/merchant_clean/amount_* stay populated for backward compat.
    group_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("rule_groups.id", ondelete="SET NULL")
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    label: Mapped[str | None] = mapped_column(String(120))
    conditions: Mapped[dict | None] = mapped_column(JSONB)
    actions: Mapped[list | None] = mapped_column(JSONB)


class RuleGroup(Base):
    """Named rule group for ordering user rules (sure-style groups)."""

    __tablename__ = "rule_groups"
    __table_args__ = (
        UniqueConstraint("person_id", "name", name="uq_rule_groups_person_name"),
        Index("ix_rule_groups_person_id", "person_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("persons.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class RuleRunLog(Base):
    """Per-run rule-engine telemetry: aggregate rows (rule_id NULL) and
    per-matched-rule rows power health / run-history views."""

    __tablename__ = "rule_run_logs"
    __table_args__ = (
        Index("ix_rule_run_logs_person_started", "person_id", "started_at"),
        Index("ix_rule_run_logs_rule_id", "rule_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("persons.id", ondelete="CASCADE"), nullable=False
    )
    rule_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("category_rules.id", ondelete="CASCADE")
    )
    trigger: Mapped[str] = mapped_column(String(24), nullable=False, server_default="manual")
    scanned: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    matched: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    changed: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None] = mapped_column(Integer)


class UserCategory(Base):
    """Person-owned custom category names, separate from the built-in catalog."""

    __tablename__ = "user_categories"
    __table_args__ = (
        UniqueConstraint("person_id", "name", name="uq_user_categories_person_name"),
        Index("ix_user_categories_person_id", "person_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("persons.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


def _refresh_merchant_match_key(_mapper, _connection, target: Transaction) -> None:
    label = (target.merchant_clean or "").strip() or (target.description_raw or "")
    target.merchant_match_key = " ".join(label.lower().split()) or None


event.listen(Transaction, "before_insert", _refresh_merchant_match_key)
event.listen(Transaction, "before_update", _refresh_merchant_match_key)
