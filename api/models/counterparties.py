import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from api.core.database import Base


class Counterparty(Base):
    """Someone whose money touches my accounts — a friend, sibling, colleague.

    Stored once per person so transactions can point at it (transactions.counterparty_id)
    and running balances ("they owe me" / "I hold for them") can be derived by SUM over
    that person's transactions instead of being maintained as a separate number that can
    drift. See api/models/transactions.py::MoneyNature for which side each nature lands on.
    """

    __tablename__ = "counterparties"
    __table_args__ = (
        UniqueConstraint("person_id", "name", name="uq_counterparties_person_name"),
        Index("ix_counterparties_person_id", "person_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("persons.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String, nullable=False)
    # free-form hint only ("friend" | "family" | ...) — never drives analytics
    relationship: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
