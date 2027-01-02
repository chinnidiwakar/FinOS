import uuid
from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from api.core.database import Base

# Lifecycle statuses. The first three are detector-managed; the last three are
# "sticky" — set by the user (or, for `dismissed`, by an LLM one-off verdict) and
# never overwritten by detection (only their metrics refresh).
ACTIVE = "active"
CANDIDATE = "candidate"
CONFIRMED = "confirmed"
REJECTED = "rejected"
DISMISSED = "dismissed"

STICKY_STATUSES = frozenset({CONFIRMED, REJECTED, DISMISSED})
# Statuses surfaced as live recurring series (eligible for bill materialization).
LIVE_STATUSES = frozenset({ACTIVE, CONFIRMED})


class RecurringSeries(Base):
    """
    A detected recurring payment series for a person, keyed on a canonical
    merchant key. Persisted so detections accumulate, carry a confidence tier,
    and remember the user's verdict across runs.
    """

    __tablename__ = "recurring_series"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    person_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)

    merchant_key: Mapped[str] = mapped_column(String, nullable=False)    # canonical grouping key
    merchant_label: Mapped[str] = mapped_column(String, nullable=False)  # display name
    # 'expense' (outgoing payment) | 'income' (recurring credit — salary, pension, rent received)
    direction: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="expense", default="expense",
    )
    kind: Mapped[str] = mapped_column(String, nullable=False)            # MANDATE | UPI | CARD | OTHER
    cadence: Mapped[str] = mapped_column(String, nullable=False)         # mandate|monthly|quarterly|annual|irregular
    confidence: Mapped[str] = mapped_column(String, nullable=False)      # high | medium | uncertain
    status: Mapped[str] = mapped_column(String, nullable=False, default=ACTIVE)

    typical_amount: Mapped[float] = mapped_column(Numeric(18, 4), nullable=False)
    amount_varies: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    occurrences: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    months_seen: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    median_gap_days: Mapped[int | None] = mapped_column(Integer)
    first_seen: Mapped[date | None] = mapped_column(Date)
    last_seen: Mapped[date | None] = mapped_column(Date)
    next_expected: Mapped[date | None] = mapped_column(Date)

    suggested_category: Mapped[str | None] = mapped_column(String)
    llm_verdict: Mapped[str | None] = mapped_column(String)   # recurring | one_off | unsure
    llm_reason: Mapped[str | None] = mapped_column(String)
    last_detected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Scheduling metadata (migration 0052): expected/second most-common amounts,
    # variability flag, source account and how next_expected was derived.
    expected_amount: Mapped[float | None] = mapped_column(Numeric(18, 4))
    second_amount: Mapped[float | None] = mapped_column(Numeric(18, 4))
    variable_amount: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    source_account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("holdings.id", ondelete="SET NULL")
    )
    next_expected_source: Mapped[str] = mapped_column(
        String(16), nullable=False, default="predicted", server_default="predicted"
    )
    last_ack_payload_key: Mapped[str | None] = mapped_column(String(128))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
