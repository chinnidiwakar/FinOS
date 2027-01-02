import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from api.core.database import Base

if TYPE_CHECKING:
    from api.models.holdings import Holding
    from api.models.transactions import Transaction


class Person(Base):
    __tablename__ = "persons"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String, nullable=False)
    email: Mapped[str | None] = mapped_column(String, unique=True)
    password_hash: Mapped[str | None] = mapped_column(String)
    role:      Mapped[str]  = mapped_column(String, nullable=False, default="user")   # "admin" | "user"
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Marks the public-facing sandbox account seeded/reset nightly by
    # api/services/demo_reset.py — informational only, no request-level
    # restrictions are placed on it.
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    display_currency: Mapped[str] = mapped_column(
        String(3), nullable=False, default="INR", server_default="INR"
    )
    # Per-user SMS ingest token, sent as X-API-Key → identifies the person.
    # Plaintext bearer token (looked up by value), minted lazily; see api/repos/persons.py.
    sms_ingest_token: Mapped[str | None] = mapped_column(String, unique=True)
    # Per-user MCP token, sent as `Authorization: Bearer <token>` — the token
    # alone resolves the person (no separate X-Person-ID). Minted lazily; see
    # api/repos/persons.py + api/core/deps.py::get_person_id.
    mcp_token: Mapped[str | None] = mapped_column(String, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    holdings: Mapped[list["Holding"]] = relationship("Holding", back_populates="person", lazy="select")
    transactions: Mapped[list["Transaction"]] = relationship("Transaction", back_populates="person", lazy="select")
