import uuid
from datetime import datetime

from sqlalchemy import DateTime, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from api.core.database import Base


class StatementSecrets(Base):
    """
    Per-person encrypted secrets for unlocking bank statement PDFs.

    dob_enc       — Fernet-encrypted ISO date string ("1992-06-18")
    overrides_enc — Fernet-encrypted JSON:
                    {"<holding_id>": {"name_on_card": str, "password": str}}
                    Both keys are optional; use whichever are set.

    Never read these columns raw — go through api/repos/statement_secrets.py
    which handles encryption/decryption via api/core/crypto.py.
    """

    __tablename__ = "statement_secrets"

    person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True
    )
    dob_enc: Mapped[str | None] = mapped_column(Text)
    overrides_enc: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
