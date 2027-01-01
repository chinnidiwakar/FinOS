import uuid
from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Numeric, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from api.core.database import Base


class Bill(Base):
    """
    An upcoming or overdue payment obligation.

    status column stores only the persisted state ("open" | "paid" | "dismissed").
    The derived display states "due_soon" and "overdue" are computed from
    due_date vs. today at query time — never stored here.
    """

    __tablename__ = "bills"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    person_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String, nullable=False)        # "cc_statement" | "utility" | "subscription" | "rent" | "other"
    # Finer-grained than kind — kind="utility" alone can't distinguish electricity
    # from gas from Wi-Fi from mobile. "credit_card" | "electricity" | "gas" |
    # "wifi" | "mobile" | "subscription" | "rent" | "other" | None (older/manual
    # rows predating this column, or a utility bill from a source that doesn't know its type).
    category: Mapped[str | None] = mapped_column(String)
    biller: Mapped[str] = mapped_column(String, nullable=False)      # "Axis CC Neo", "BESCOM", "Netflix"
    account_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("holdings.id", ondelete="SET NULL"))
    amount_due: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    min_due: Mapped[float | None] = mapped_column(Numeric(18, 4))
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    statement_period: Mapped[str | None] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, nullable=False, default="open")  # open | paid | dismissed
    source: Mapped[str] = mapped_column(String, nullable=False, default="email")  # email | manual | recurring
    source_ref: Mapped[str | None] = mapped_column(String)          # gmail_msg_id or recurring key
    paid_txn_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("transactions.id", ondelete="SET NULL"))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    auto_reconcile: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true", default=True)
    bill_type: Mapped[str] = mapped_column(String(24), nullable=False, server_default="bill", default="bill")
    snoozed_until: Mapped[date | None] = mapped_column(Date)
    installment_no: Mapped[int | None]
    installment_total: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
