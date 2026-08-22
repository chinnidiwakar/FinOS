import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from api.core.database import Base


class Connection(Base):
    """
    A per-profile connection to an external service (OAuth connector).

    Tokens are stored Fernet-encrypted (api/core/crypto.py) — never read these
    columns raw; go through api/repos/connections.py which decrypts.
    """

    __tablename__ = "connections"
    __table_args__ = (
        UniqueConstraint("person_id", "provider", "external_account", name="uq_connection_account"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    person_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String, nullable=False)         # "google"
    external_account: Mapped[str | None] = mapped_column(String)         # connected email
    access_token: Mapped[str | None] = mapped_column(Text)               # encrypted
    refresh_token: Mapped[str] = mapped_column(Text, nullable=False)     # encrypted
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scopes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String, nullable=False, default="active")  # active|error|revoked
    auto_sync: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
