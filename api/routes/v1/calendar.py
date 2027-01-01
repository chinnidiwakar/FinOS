"""Bill calendar feed: public tokenised ICS + authenticated feed token management."""

import secrets
from datetime import date, datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import select

from api.core.config import settings
from api.core.deps import DB, PersonID
from api.models.bill_occurrences import CalendarFeed
from api.schemas.paychecks import CalendarFeedRead
from api.services.bill_occurrences import calendar_events
from api.services.calendar_ics import build_ics

router = APIRouter()


def _feed_url(token: str) -> str:
    base = settings.public_base_url.rstrip("/")
    return f"{base}/api/v1/calendar/bills.ics?token={token}"


async def _active_feed(db, person_id: UUID) -> CalendarFeed | None:
    return (
        await db.execute(
            select(CalendarFeed)
            .where(
                CalendarFeed.person_id == person_id,
                CalendarFeed.revoked_at.is_(None),
            )
            .order_by(CalendarFeed.created_at.desc())
        )
    ).scalars().first()


@router.get("/bills.ics")
async def bills_ics(db: DB, token: str = Query(...)):
    feed = (
        await db.execute(
            select(CalendarFeed).where(
                CalendarFeed.token == token,
                CalendarFeed.revoked_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if feed is None:
        raise HTTPException(status_code=404, detail="Calendar feed not found")
    today = date.today()
    events = await calendar_events(db, feed.person_id, today, today + timedelta(days=60))
    return Response(content=build_ics(events), media_type="text/calendar; charset=utf-8")


@router.get("/feed", response_model=CalendarFeedRead)
async def get_calendar_feed(db: DB, person_id: PersonID):
    feed = await _active_feed(db, person_id)
    if feed is None:
        return CalendarFeedRead()
    return CalendarFeedRead(token=feed.token, url=_feed_url(feed.token))


@router.post("/feed", response_model=CalendarFeedRead)
async def create_or_rotate_calendar_feed(db: DB, person_id: PersonID):
    token = secrets.token_urlsafe(32)
    feed = await _active_feed(db, person_id)
    if feed is not None:
        feed.token = token
    else:
        feed = CalendarFeed(id=uuid4(), person_id=person_id, token=token)
        db.add(feed)
    await db.commit()
    await db.refresh(feed)
    return CalendarFeedRead(token=feed.token, url=_feed_url(feed.token))


@router.delete("/feed")
async def revoke_calendar_feed(db: DB, person_id: PersonID):
    feeds = (
        await db.execute(
            select(CalendarFeed).where(
                CalendarFeed.person_id == person_id,
                CalendarFeed.revoked_at.is_(None),
            )
        )
    ).scalars().all()
    now = datetime.now(timezone.utc)
    for feed in feeds:
        feed.revoked_at = now
    await db.commit()
    return {"ok": True}
