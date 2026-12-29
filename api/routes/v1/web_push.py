"""Web Push Notifications routes (#15): VAPID config, subscription CRUD, and graceful test send."""

from __future__ import annotations

import json
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from api.core.config import settings
from api.core.deps import DB, PersonID
from api.models.sure_advanced import WebPushSubscription

router = APIRouter()


class WebPushKeys(BaseModel):
    p256dh: str = Field(..., min_length=10)
    auth: str = Field(..., min_length=4)


class WebPushSubscribeRequest(BaseModel):
    endpoint: str = Field(..., min_length=10)
    keys: WebPushKeys
    notify_bills: bool = True
    notify_large_txns: bool = True
    notify_price_changes: bool = True


class WebPushSubscriptionRead(BaseModel):
    id: UUID
    endpoint: str
    user_agent: str | None
    notify_bills: bool
    notify_large_txns: bool
    notify_price_changes: bool
    created_at: datetime
    last_seen_at: datetime


class WebPushConfigResponse(BaseModel):
    enabled: bool
    vapid_public_key: str | None
    subscription_count: int


@router.get("/config", response_model=WebPushConfigResponse)
async def web_push_config(db: DB, person_id: PersonID):
    count = (
        await db.execute(select(func.count()).select_from(WebPushSubscription).where(WebPushSubscription.person_id == person_id))
    ).scalar_one()
    has_vapid = bool(settings.vapid_public_key and settings.vapid_private_key)
    return WebPushConfigResponse(
        enabled=has_vapid,
        vapid_public_key=settings.vapid_public_key if has_vapid else None,
        subscription_count=int(count or 0),
    )


@router.get("/subscriptions", response_model=list[WebPushSubscriptionRead])
async def list_subscriptions(db: DB, person_id: PersonID):
    rows = (
        await db.execute(
            select(WebPushSubscription)
            .where(WebPushSubscription.person_id == person_id)
            .order_by(WebPushSubscription.created_at.desc())
        )
    ).scalars().all()
    return [
        WebPushSubscriptionRead(
            id=r.id,
            endpoint=r.endpoint,
            user_agent=r.user_agent,
            notify_bills=r.notify_bills,
            notify_large_txns=r.notify_large_txns,
            notify_price_changes=r.notify_price_changes,
            created_at=r.created_at,
            last_seen_at=r.last_seen_at,
        )
        for r in rows
    ]


@router.post("/subscriptions", response_model=WebPushSubscriptionRead, status_code=201)
async def subscribe(body: WebPushSubscribeRequest, request: Request, db: DB, person_id: PersonID):
    ua = (request.headers.get("user-agent") or "")[:255] or None
    existing = (
        await db.execute(select(WebPushSubscription).where(WebPushSubscription.endpoint == body.endpoint))
    ).scalar_one_or_none()
    if existing and existing.person_id != person_id:
        raise HTTPException(status_code=409, detail="Subscription endpoint is registered to another account")
    if existing:
        existing.p256dh = body.keys.p256dh
        existing.auth = body.keys.auth
        existing.user_agent = ua
        existing.notify_bills = body.notify_bills
        existing.notify_large_txns = body.notify_large_txns
        existing.notify_price_changes = body.notify_price_changes
        row = existing
    else:
        row = WebPushSubscription(
            person_id=person_id,
            endpoint=body.endpoint,
            p256dh=body.keys.p256dh,
            auth=body.keys.auth,
            user_agent=ua,
            notify_bills=body.notify_bills,
            notify_large_txns=body.notify_large_txns,
            notify_price_changes=body.notify_price_changes,
        )
        db.add(row)
    await db.commit()
    await db.refresh(row)
    return WebPushSubscriptionRead(
        id=row.id,
        endpoint=row.endpoint,
        user_agent=row.user_agent,
        notify_bills=row.notify_bills,
        notify_large_txns=row.notify_large_txns,
        notify_price_changes=row.notify_price_changes,
        created_at=row.created_at,
        last_seen_at=row.last_seen_at,
    )


@router.delete("/subscriptions/{sub_id}")
async def unsubscribe(sub_id: UUID, db: DB, person_id: PersonID):
    row = (
        await db.execute(
            select(WebPushSubscription).where(WebPushSubscription.id == sub_id, WebPushSubscription.person_id == person_id)
        )
    ).scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Subscription not found")
    await db.delete(row)
    await db.commit()
    return {"ok": True}


@router.post("/test")
async def send_test_push(db: DB, person_id: PersonID):
    if not (settings.vapid_public_key and settings.vapid_private_key):
        return {"sent": 0, "reason": "vapid_not_configured"}
    try:
        from pywebpush import webpush  # type: ignore[import-not-found]
    except ImportError:
        return {"sent": 0, "reason": "pywebpush_not_installed"}

    rows = (
        await db.execute(select(WebPushSubscription).where(WebPushSubscription.person_id == person_id))
    ).scalars().all()
    if not rows:
        return {"sent": 0, "reason": "no_subscriptions"}

    payload = json.dumps({"title": "FinSure", "body": "Web Push notifications are working!"})
    sent = 0
    for r in rows:
        try:
            webpush(
                subscription_info={"endpoint": r.endpoint, "keys": {"p256dh": r.p256dh, "auth": r.auth}},
                data=payload,
                vapid_private_key=settings.vapid_private_key,
                vapid_claims={"sub": settings.vapid_subject or "mailto:admin@example.com"},
            )
            sent += 1
        except Exception:
            continue
    return {"sent": sent, "total": len(rows)}
