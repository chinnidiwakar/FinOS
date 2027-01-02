"""
Recurring-series repository — single enforcement point for person_id scoping on
recurring_series (CLAUDE.md rule 4).

Write path (upsert_series) is used by the detection sync orchestrator; it is
"sticky-aware": once the user has decided a series (confirmed/rejected/dismissed)
detection refreshes only its metrics, never its status/confidence. Read +
lifecycle paths back the /v1/recurring API.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.recurring import STICKY_STATUSES, RecurringSeries


async def upsert_series(
    db: AsyncSession,
    *,
    person_id: UUID,
    merchant_key: str,
    merchant_label: str,
    kind: str,
    cadence: str,
    confidence: str,
    status: str,
    typical_amount: Decimal,
    amount_varies: bool,
    occurrences: int,
    months_seen: int,
    median_gap_days: int | None,
    first_seen: date | None,
    last_seen: date | None,
    next_expected: date | None,
    direction: str = "expense",
    expected_amount: Decimal | None = None,
    second_amount: Decimal | None = None,
    variable_amount: bool = False,
    source_account_id: UUID | None = None,
) -> RecurringSeries:
    """
    Insert or update a series identified by (person_id, direction, merchant_key).

    `direction` is part of the identity: an outgoing "rent" series and an
    incoming "rent received" credit series (or any same-key pair) are tracked
    independently so income never merges into an expense series.

    For a row the user has already decided (status in STICKY_STATUSES) only the
    observed metrics refresh — status, confidence and cadence are preserved so a
    user verdict is never silently undone by a later detection run.
    """
    res = await db.execute(
        select(RecurringSeries).where(
            RecurringSeries.person_id == person_id,
            RecurringSeries.direction == direction,
            RecurringSeries.merchant_key == merchant_key,
        )
    )
    existing = res.scalar_one_or_none()
    now = datetime.now(timezone.utc)

    if existing is not None:
        # Metrics always refresh.
        existing.merchant_label = merchant_label
        existing.typical_amount = typical_amount
        existing.amount_varies = amount_varies
        existing.occurrences = occurrences
        existing.months_seen = months_seen
        existing.median_gap_days = median_gap_days
        existing.first_seen = first_seen
        existing.last_seen = last_seen
        existing.next_expected = next_expected
        existing.expected_amount = expected_amount if expected_amount is not None else typical_amount
        existing.second_amount = second_amount
        existing.variable_amount = variable_amount
        existing.source_account_id = source_account_id
        existing.last_detected_at = now
        # Classification only refreshes for detector-managed rows. A series
        # the LLM already confirmed "recurring" is also protected even though
        # its status ("active") isn't in STICKY_STATUSES: the raw detector
        # tier for a genuinely-recurring-but-variable-amount series (rent,
        # etc.) legitimately lands in "uncertain" most runs, and
        # adjudicate_candidates never revisits a series once llm_verdict is
        # set — without this guard every LLM-confirmed series would silently
        # regress to "candidate" on the very next sync after its adjudication
        # and stay stuck there forever (see CLAUDE.md).
        if existing.status not in STICKY_STATUSES and existing.llm_verdict != "recurring":
            existing.kind = kind
            existing.cadence = cadence
            existing.confidence = confidence
            existing.status = status
        await db.flush()
        return existing

    series = RecurringSeries(
        person_id=person_id,
        merchant_key=merchant_key,
        merchant_label=merchant_label,
        direction=direction,
        kind=kind,
        cadence=cadence,
        confidence=confidence,
        status=status,
        typical_amount=typical_amount,
        amount_varies=amount_varies,
        occurrences=occurrences,
        months_seen=months_seen,
        median_gap_days=median_gap_days,
        first_seen=first_seen,
        last_seen=last_seen,
        next_expected=next_expected,
        expected_amount=expected_amount if expected_amount is not None else typical_amount,
        second_amount=second_amount,
        variable_amount=variable_amount,
        source_account_id=source_account_id,
        last_detected_at=now,
    )
    db.add(series)
    await db.flush()
    return series


async def list_series(
    db: AsyncSession,
    person_id: UUID,
    *,
    statuses: list[str] | None = None,
) -> list[RecurringSeries]:
    """Return series for a person, optionally filtered by status, biggest first."""
    stmt = select(RecurringSeries).where(RecurringSeries.person_id == person_id)
    if statuses:
        stmt = stmt.where(RecurringSeries.status.in_(statuses))
    stmt = stmt.order_by(RecurringSeries.typical_amount.desc())
    res = await db.execute(stmt)
    return list(res.scalars())


async def get_series(db: AsyncSession, person_id: UUID, series_id: UUID) -> RecurringSeries | None:
    res = await db.execute(
        select(RecurringSeries).where(
            RecurringSeries.id == series_id,
            RecurringSeries.person_id == person_id,
        )
    )
    return res.scalar_one_or_none()


async def set_status(
    db: AsyncSession,
    person_id: UUID,
    series_id: UUID,
    status: str,
) -> RecurringSeries | None:
    """Apply a user verdict (confirmed / rejected / dismissed / active)."""
    series = await get_series(db, person_id, series_id)
    if series is None:
        return None
    series.status = status
    await db.flush()
    return series
