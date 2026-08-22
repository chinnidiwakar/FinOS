"""
Shared writer for the unified ingest activity log (ingest_events table).

Both the SMS ingest endpoint and the email ingest service call record_event()
after each message is processed. The call is best-effort — exceptions are
swallowed so a logging failure never aborts an ingest run.

raw_body is only stored for failure statuses (skipped / unresolved_account /
error) and is trimmed to 4 000 chars to keep storage bounded.
"""

from __future__ import annotations

import logging
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

_FAILURE_STATUSES = {"skipped", "unresolved_account", "error"}
_RAW_BODY_MAX = 4_000


async def record_event(
    db: AsyncSession,
    *,
    channel: str,
    status: str,
    person_id: UUID | None = None,
    sender: str | None = None,
    subject: str | None = None,
    raw_body: str | None = None,
    bank: str | None = None,
    last4: str | None = None,
    amount: Decimal | float | None = None,
    direction: str | None = None,
    txn_ref: str | None = None,
    error: str | None = None,
    txn_id: UUID | None = None,
    external_id: str | None = None,
    received_at: datetime | None = None,
) -> None:
    """Insert one row into ingest_events. Never raises."""
    try:
        body_to_store: str | None = None
        if raw_body and status in _FAILURE_STATUSES:
            body_to_store = raw_body[:_RAW_BODY_MAX]

        await db.execute(
            text("""
                INSERT INTO ingest_events
                    (channel, person_id, status, sender, subject, raw_body,
                     bank, last4, amount, direction, txn_ref, error,
                     txn_id, external_id, received_at, processed_at)
                VALUES
                    (:channel, :person_id, :status, :sender, :subject, :raw_body,
                     :bank, :last4, :amount, :direction, :txn_ref, :error,
                     :txn_id, :external_id, :received_at, now())
            """),
            {
                "channel": channel,
                "person_id": str(person_id) if person_id else None,
                "status": status,
                "sender": sender,
                "subject": subject,
                "raw_body": body_to_store,
                "bank": bank,
                "last4": last4,
                "amount": float(amount) if amount is not None else None,
                "direction": direction,
                "txn_ref": txn_ref,
                "error": error,
                "txn_id": str(txn_id) if txn_id else None,
                "external_id": external_id,
                "received_at": received_at,
            },
        )
        await db.commit()
    except Exception:
        logger.exception("ingest_log: failed to record event (non-fatal)")
