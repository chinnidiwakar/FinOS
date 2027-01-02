"""Models for Sure features #12–#15: TOTP MFA, Loans/EMI, Retirement Planner, Web Push."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from api.core.database import Base


class UserMfa(Base):
    __tablename__ = "user_mfa"

    person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("persons.id", ondelete="CASCADE"), primary_key=True
    )
    secret_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # SHA-256 hex digests of remaining single-use recovery codes.
    backup_codes_hash: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class Loan(Base):
    __tablename__ = "loans"
    __table_args__ = (Index("ix_loans_person_id", "person_id"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("persons.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    lender: Mapped[str | None] = mapped_column(String(120), nullable=True)
    loan_type: Mapped[str] = mapped_column(String(40), nullable=False, default="personal")
    principal_amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    outstanding_balance: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    annual_interest_rate: Mapped[Decimal] = mapped_column(Numeric(6, 3), nullable=False)
    tenure_months: Mapped[int] = mapped_column(Integer, nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    emi_amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    emi_day: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    holding_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("holdings.id", ondelete="SET NULL"), nullable=True
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class RetirementPlan(Base):
    __tablename__ = "retirement_plans"

    person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("persons.id", ondelete="CASCADE"), primary_key=True
    )
    current_age: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    retirement_age: Mapped[int] = mapped_column(Integer, nullable=False, default=55)
    life_expectancy: Mapped[int] = mapped_column(Integer, nullable=False, default=85)
    current_corpus: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=Decimal("0"))
    monthly_contribution: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=Decimal("0"))
    monthly_expense_today: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=Decimal("50000"))
    expected_return_pct: Mapped[Decimal] = mapped_column(Numeric(6, 3), nullable=False, default=Decimal("10.000"))
    return_volatility_pct: Mapped[Decimal] = mapped_column(
        Numeric(6, 3), nullable=False, default=Decimal("12.000")
    )
    inflation_pct: Mapped[Decimal] = mapped_column(Numeric(6, 3), nullable=False, default=Decimal("6.000"))
    safe_withdrawal_pct: Mapped[Decimal] = mapped_column(Numeric(6, 3), nullable=False, default=Decimal("4.000"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class WebPushSubscription(Base):
    __tablename__ = "web_push_subscriptions"
    __table_args__ = (Index("ix_web_push_subscriptions_person_id", "person_id"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("persons.id", ondelete="CASCADE"), nullable=False
    )
    endpoint: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    p256dh: Mapped[str] = mapped_column(Text, nullable=False)
    auth: Mapped[str] = mapped_column(Text, nullable=False)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notify_bills: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notify_large_txns: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notify_price_changes: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
