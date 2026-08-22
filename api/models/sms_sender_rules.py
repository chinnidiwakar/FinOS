import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from api.core.database import Base


class SmsSenderRule(Base):
    """
    A backend-configurable SMS sender the Android app should forward for
    ingestion. Replaces the app's old hardcoded MONITORED_SENDERS set —
    Android fetches the active list via GET /v1/ingest/sms/senders instead of
    needing a release to add a new sender (e.g. a new wallet provider).
    """

    __tablename__ = "sms_sender_rules"
    __table_args__ = (
        UniqueConstraint("person_id", "sender_pattern", name="uq_sms_sender_rule"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("persons.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sender_pattern: Mapped[str] = mapped_column(String, nullable=False)  # lowercase substring, e.g. "pluxee"
    provider: Mapped[str] = mapped_column(String, nullable=False)       # display name, e.g. "Pluxee"
    kind: Mapped[str] = mapped_column(String, nullable=False)           # "bank" | "wallet"
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
