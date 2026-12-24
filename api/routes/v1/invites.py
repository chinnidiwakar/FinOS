"""
Admin-only invite code management & global signup kill-switch.

Allows admins to turn signups completely ON or OFF without editing `.env` or
restarting Docker, and to generate/revoke expiring invite codes (default:
max_uses=5, expires_in_days=7).
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from api.core.config import settings
from api.core.deps import DB, AdminPerson
from api.models.invites import AppSetting, InviteCode
from api.schemas.invites import (
    InviteCodeCreate,
    InviteCodeCreated,
    InviteCodeRead,
    SignupSettingsRead,
    SignupSettingsUpdate,
)

router = APIRouter()

_SIGNUPS_ENABLED_KEY = "signups_enabled"


def hash_invite_code(code: str) -> str:
    return hashlib.sha256(code.strip().encode("utf-8")).hexdigest()


def _invite_status(inv: InviteCode, now: datetime) -> str:
    if inv.revoked_at is not None:
        return "revoked"
    if inv.expires_at is not None and inv.expires_at <= now:
        return "expired"
    if inv.use_count >= inv.max_uses:
        return "exhausted"
    return "active"


def _to_read(inv: InviteCode, now: datetime | None = None) -> InviteCodeRead:
    now = now or datetime.now(timezone.utc)
    return InviteCodeRead(
        id=inv.id,
        code_prefix=inv.code_prefix,
        label=inv.label,
        max_uses=inv.max_uses,
        use_count=inv.use_count,
        expires_at=inv.expires_at,
        revoked_at=inv.revoked_at,
        created_at=inv.created_at,
        status=_invite_status(inv, now),
    )


async def is_signups_globally_enabled(db: AsyncSession) -> bool:
    """Returns True unless admin explicitly flipped `signups_enabled` to 'false'."""
    row = await db.execute(select(AppSetting.value).where(AppSetting.key == _SIGNUPS_ENABLED_KEY))
    val = row.scalar_one_or_none()
    if val is None:
        return True
    return val.strip().lower() not in ("false", "0", "no", "off")


@router.get("/settings", response_model=SignupSettingsRead)
async def get_signup_settings(_admin: AdminPerson, db: DB):
    return SignupSettingsRead(
        signups_enabled=await is_signups_globally_enabled(db),
        env_code_configured=bool(settings.signup_code),
    )


@router.patch("/settings", response_model=SignupSettingsRead)
async def update_signup_settings(body: SignupSettingsUpdate, _admin: AdminPerson, db: DB):
    value = "true" if body.signups_enabled else "false"
    stmt = (
        pg_insert(AppSetting)
        .values(key=_SIGNUPS_ENABLED_KEY, value=value)
        .on_conflict_do_update(index_elements=[AppSetting.key], set_={"value": value})
    )
    await db.execute(stmt)
    await db.commit()
    return SignupSettingsRead(
        signups_enabled=body.signups_enabled,
        env_code_configured=bool(settings.signup_code),
    )


@router.get("", response_model=list[InviteCodeRead])
async def list_invite_codes(_admin: AdminPerson, db: DB):
    now = datetime.now(timezone.utc)
    rows = (
        await db.execute(select(InviteCode).order_by(InviteCode.created_at.desc()))
    ).scalars().all()
    return [_to_read(inv, now) for inv in rows]


@router.post("", response_model=InviteCodeCreated, status_code=201)
async def create_invite_code(body: InviteCodeCreate, admin: AdminPerson, db: DB):
    raw_code = secrets.token_urlsafe(12)
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(days=body.expires_in_days) if body.expires_in_days else None

    inv = InviteCode(
        id=uuid4(),
        code_hash=hash_invite_code(raw_code),
        code_prefix=raw_code[:6],
        label=body.label.strip() if body.label else None,
        max_uses=body.max_uses,
        use_count=0,
        expires_at=expires_at,
        created_by=admin.id,
    )
    db.add(inv)
    await db.commit()
    await db.refresh(inv)
    read = _to_read(inv, now)
    return InviteCodeCreated(**read.model_dump(), code=raw_code)


@router.delete("/{invite_id}")
async def revoke_invite_code(invite_id: UUID, _admin: AdminPerson, db: DB):
    inv = (
        await db.execute(select(InviteCode).where(InviteCode.id == invite_id))
    ).scalar_one_or_none()
    if inv is None:
        raise HTTPException(status_code=404, detail="Invite code not found")
    if inv.revoked_at is None:
        inv.revoked_at = datetime.now(timezone.utc)
        await db.commit()
    return {"ok": True}
