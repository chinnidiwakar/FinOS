import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from api.core.database import Base

if TYPE_CHECKING:
    from api.models.persons import Person
    from api.models.transactions import Transaction


class Holding(Base):
    """
    Unified holding — covers bank accounts, credit cards, MFs, stocks,
    PPF, FDs, real estate, crypto, anything with a value.
    Cards: holding_type='credit_card', is_asset=False.
    Extensibility via metadata JSONB — never add columns for new instrument types.
    """

    __tablename__ = "holdings"
    __table_args__ = (
        Index("ix_holdings_person_id", "person_id"),
        Index("ix_holdings_holding_type", "holding_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    person_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("persons.id"), nullable=False)
    holding_type: Mapped[str] = mapped_column(String, nullable=False)
    nickname: Mapped[str] = mapped_column(String, nullable=False)
    institution: Mapped[str | None] = mapped_column(String)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    is_asset: Mapped[bool] = mapped_column(Boolean, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    metadata_: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    person: Mapped["Person"] = relationship("Person", back_populates="holdings")
    transactions: Mapped[list["Transaction"]] = relationship("Transaction", back_populates="account", lazy="select")
    valuations: Mapped[list["HoldingValuation"]] = relationship("HoldingValuation", back_populates="holding", lazy="select")
    flows: Mapped[list["HoldingFlow"]] = relationship("HoldingFlow", back_populates="holding", lazy="select")


class HoldingValuation(Base):
    """Point-in-time value snapshot for a holding. One per holding per date."""

    __tablename__ = "holding_valuations"
    __table_args__ = (
        UniqueConstraint("holding_id", "as_of_date", name="holding_valuations_holding_id_as_of_date_key"),
        Index("ix_holding_valuations_holding_id", "holding_id"),
        Index("ix_holding_valuations_as_of_date", "as_of_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    holding_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("holdings.id"), nullable=False)
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    value: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(24, 8))
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    source: Mapped[str] = mapped_column(String, nullable=False)  # 'manual' | 'mcp_indmoney' | 'mcp_groww' | 'parser'
    raw_payload: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # Real sync timestamp — distinct from as_of_date (which trading day's
    # price this is). Updated on every write, including same-day re-upserts,
    # so "last synced" freshness labels reflect actual sync recency instead
    # of being frozen to midnight of as_of_date. See migration 0026.
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    holding: Mapped["Holding"] = relationship("Holding", back_populates="valuations")


class HoldingFlow(Base):
    """Cash movement into or out of a holding (contribution, sell, dividend, etc.)."""

    __tablename__ = "holding_flows"
    __table_args__ = (
        Index("ix_holding_flows_holding_id", "holding_id"),
        Index("ix_holding_flows_flow_date", "flow_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    holding_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("holdings.id"), nullable=False)
    flow_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    flow_type: Mapped[str] = mapped_column(String, nullable=False)  # 'contribution' | 'withdrawal' | 'dividend' | 'interest' | 'buy' | 'sell'
    linked_transaction_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("transactions.id"))
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    holding: Mapped["Holding"] = relationship("Holding", back_populates="flows")
    linked_transaction: Mapped["Transaction | None"] = relationship("Transaction")
