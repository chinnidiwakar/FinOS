"""
Recurring-series routes (/v1/recurring).

GET   /v1/recurring            — live series + the human review queue
POST  /v1/recurring/sync       — re-detect + LLM-adjudicate uncertain candidates
PATCH /v1/recurring/{id}       — record a user verdict (confirm/reject/dismiss/restore)
"""

from __future__ import annotations

from datetime import date as _date
from datetime import timedelta as _timedelta
from decimal import Decimal as _Decimal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel as _BaseModel

from api.core.deps import DB, PersonID
from api.models.recurring import ACTIVE, CANDIDATE, CONFIRMED, DISMISSED, LIVE_STATUSES, REJECTED
from api.repos import recurring as repo
from api.schemas.recurring import (
    RecurringAckRequest,
    RecurringCalendarEvent,
    RecurringList,
    RecurringSeriesRead,
    RecurringSyncResult,
    RecurringUpcomingItem,
    RecurringUpcomingList,
    RecurringVerdict,
)
from api.services.recurring_sync import sync_recurring_series

router = APIRouter()

_VALID_VERDICTS = {CONFIRMED, REJECTED, DISMISSED, ACTIVE}


@router.get("", response_model=RecurringList)
async def list_recurring(person_id: PersonID, db: DB):
    """Live series (active/confirmed) plus the candidate review queue."""
    live = await repo.list_series(db, person_id, statuses=list(LIVE_STATUSES))
    candidates = await repo.list_series(db, person_id, statuses=[CANDIDATE])
    return RecurringList(
        active=[RecurringSeriesRead.model_validate(s) for s in live],
        candidates=[RecurringSeriesRead.model_validate(s) for s in candidates],
    )


@router.post("/sync", response_model=RecurringSyncResult)
async def sync_recurring(person_id: PersonID, db: DB, use_llm: bool = True):
    """Re-run detection and (optionally) LLM adjudication of uncertain candidates."""
    stats = await sync_recurring_series(db, person_id, use_llm=use_llm)
    return RecurringSyncResult(**stats)


@router.patch("/{series_id}", response_model=RecurringSeriesRead)
async def patch_recurring(series_id: UUID, body: RecurringVerdict, person_id: PersonID, db: DB):
    if body.status not in _VALID_VERDICTS:
        raise HTTPException(
            status_code=400,
            detail=f"status must be one of {sorted(_VALID_VERDICTS)}",
        )
    series = await repo.set_status(db, person_id, series_id, body.status)
    if series is None:
        raise HTTPException(status_code=404, detail="Recurring series not found")
    await db.commit()
    return RecurringSeriesRead.model_validate(series)


class PriceChangeAlert(_BaseModel):
    series_id: UUID
    merchant_label: str
    previous_amount: _Decimal
    latest_amount: _Decimal
    delta_amount: _Decimal
    delta_pct: float
    last_seen: _date | None


def detect_price_changes(series_rows, latest_by_key: dict[str, tuple[_Decimal, _date]]) -> list[PriceChangeAlert]:
    """Pure helper: flag active/confirmed expense series whose latest charge rose >= 3% and >= ₹20."""
    alerts: list[PriceChangeAlert] = []
    for s in series_rows:
        if getattr(s, "direction", "expense") != "expense":  # income credits aren't bills whose price can rise
            continue
        info = latest_by_key.get(s.merchant_key)
        if not info:
            continue
        latest_amt, latest_dt = info
        prev_amt = _Decimal(str(s.typical_amount))
        if prev_amt <= 0:
            continue
        delta = latest_amt - prev_amt
        pct = float((delta / prev_amt) * 100)
        if delta >= _Decimal("20") and pct >= 3.0:
            alerts.append(
                PriceChangeAlert(
                    series_id=s.id,
                    merchant_label=s.merchant_label,
                    previous_amount=prev_amt.quantize(_Decimal("0.01")),
                    latest_amount=latest_amt.quantize(_Decimal("0.01")),
                    delta_amount=delta.quantize(_Decimal("0.01")),
                    delta_pct=round(pct, 1),
                    last_seen=latest_dt,
                )
            )
    alerts.sort(key=lambda a: a.delta_pct, reverse=True)
    return alerts


@router.get("/price-changes", response_model=list[PriceChangeAlert])
async def get_price_changes(person_id: PersonID, db: DB):
    """Flag recurring bills/subscriptions whose latest payment jumped above typical amount (#6 from sure)."""
    from sqlalchemy import select
    from api.models.transactions import Transaction
    from api.services.recurring import series_key

    live = [
        s for s in await repo.list_series(db, person_id, statuses=list(LIVE_STATUSES))
        if s.direction == "expense"
    ]
    if not live:
        return []
    keys = {s.merchant_key for s in live}
    txns = (
        await db.execute(
            select(Transaction)
            .where(Transaction.person_id == person_id, Transaction.amount < 0)
            .order_by(Transaction.txn_date.desc())
            .limit(500)
        )
    ).scalars().all()
    latest_by_key: dict[str, tuple[_Decimal, _date]] = {}
    for t in txns:
        # series_key() is the same normaliser recurring detection used to build
        # series.merchant_key — comparing against normalize_merchant()'s
        # (kind, label) tuple never matched, so no alert could ever fire.
        sk = series_key(t.description_raw, t.merchant_clean)
        if sk is None:
            continue
        key = sk[1]
        if key in keys and key not in latest_by_key:
            latest_by_key[key] = (abs(_Decimal(str(t.amount))), t.txn_date)
    return detect_price_changes(live, latest_by_key)


# ── Scheduling: upcoming occurrences, calendar events, acknowledgement ──────

def _gap_days(series) -> int | None:
    cadence = (series.cadence or "").lower()
    fixed = {"monthly": 30, "quarterly": 91, "annual": 365}
    if cadence in fixed:
        return fixed[cadence]
    if series.median_gap_days and series.median_gap_days > 0:
        return series.median_gap_days
    if cadence == "mandate":
        return 30
    return None


def _series_amount(series) -> _Decimal:
    value = series.expected_amount if series.expected_amount is not None else series.typical_amount
    return _Decimal(str(value)).quantize(_Decimal("0.01"))


def _occurrences(series, start: _date, end: _date, *, limit: int = 200) -> list[_date]:
    gap = _gap_days(series)
    if not gap or gap <= 0:
        return []
    anchor = series.next_expected or (
        series.last_seen + _timedelta(days=gap) if series.last_seen else None
    )
    if anchor is None:
        return []
    if anchor < start:
        steps = ((start - anchor).days + gap - 1) // gap
        anchor = anchor + _timedelta(days=steps * gap)
    out: list[_date] = []
    current = anchor
    while current <= end and len(out) < limit:
        if current >= start:
            out.append(current)
        current = current + _timedelta(days=gap)
    return out


@router.get("/upcoming", response_model=RecurringUpcomingList)
async def upcoming_recurring(
    person_id: PersonID,
    db: DB,
    days: int = Query(default=30, ge=1, le=365),
):
    """Projected live-series occurrences for the next `days` days, with totals."""
    today = _date.today()
    end = today + _timedelta(days=days)
    live = await repo.list_series(db, person_id, statuses=list(LIVE_STATUSES))
    items: list[RecurringUpcomingItem] = []
    income_total = _Decimal("0.00")
    expense_total = _Decimal("0.00")
    for series in live:
        amount = _series_amount(series)
        for due in _occurrences(series, today, end):
            items.append(
                RecurringUpcomingItem(
                    series_id=series.id,
                    merchant_label=series.merchant_label,
                    due_date=due,
                    amount=amount,
                    direction=series.direction,
                    cadence=series.cadence,
                    status=series.status,
                    source_account_id=series.source_account_id,
                    variable_amount=bool(series.variable_amount),
                )
            )
            if series.direction == "income":
                income_total += amount
            else:
                expense_total += amount
    items.sort(key=lambda item: (item.due_date, item.merchant_label.lower()))
    return RecurringUpcomingList(
        items=items, income_total=income_total, expense_total=expense_total
    )


@router.get("/calendar", response_model=list[RecurringCalendarEvent])
async def recurring_calendar(
    person_id: PersonID,
    db: DB,
    from_date: _date = Query(alias="from"),
    to_date: _date = Query(alias="to"),
):
    """Projected recurring-series occurrences between two dates (calendar UI)."""
    if to_date < from_date:
        raise HTTPException(status_code=422, detail="to must be on or after from")
    live = await repo.list_series(db, person_id, statuses=list(LIVE_STATUSES))
    events: list[RecurringCalendarEvent] = []
    for series in live:
        amount = _series_amount(series)
        for due in _occurrences(series, from_date, to_date):
            events.append(
                RecurringCalendarEvent(
                    date=due,
                    series_id=series.id,
                    title=series.merchant_label,
                    amount=amount,
                    direction=series.direction,
                    cadence=series.cadence,
                    source_account_id=series.source_account_id,
                )
            )
    events.sort(key=lambda e: (e.date, e.title.lower()))
    return events


@router.post("/{series_id}/ack", response_model=RecurringSeriesRead)
async def ack_recurring(
    series_id: UUID, body: RecurringAckRequest, person_id: PersonID, db: DB
):
    """Acknowledge an occurrence: record payload key and optionally shift the schedule."""
    if body.shift not in ("this_and_future", "this_only"):
        raise HTTPException(status_code=422, detail="shift must be this_and_future or this_only")
    series = await repo.get_series(db, person_id, series_id)
    if series is None:
        raise HTTPException(status_code=404, detail="Recurring series not found")
    if body.payload_key:
        series.last_ack_payload_key = body.payload_key
    if body.shift == "this_and_future":
        gap = _gap_days(series) or 30
        base = body.paid_on or series.next_expected or _date.today()
        series.next_expected = base + _timedelta(days=gap)
        series.next_expected_source = "ack"
        if body.paid_on and (series.last_seen is None or body.paid_on > series.last_seen):
            series.last_seen = body.paid_on
    await db.commit()
    await db.refresh(series)
    return RecurringSeriesRead.model_validate(series)
