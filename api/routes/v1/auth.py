"""
Authentication routes.

POST /v1/auth/signup         — create account with invite code
POST /v1/auth/login          — email + password → session cookie
POST /v1/auth/logout         — invalidate the current session
POST /v1/auth/change-password — change password (requires current session)
GET  /v1/auth/me             — return current person info
"""

import secrets
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError

from api.core.config import settings
from api.core.deps import DB
from api.core.redis import get_redis
from api.core.session import (
    ABSOLUTE_SECONDS, COOKIE_NAME, create_session,
    invalidate_session, validate_session,
)
from api.models.persons import Person

router = APIRouter()

_limiter = Limiter(key_func=get_remote_address)

try:
    from argon2 import PasswordHasher
    _ph = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)
except ImportError:
    _ph = None


def _hash_password(password: str) -> str:
    if _ph is None:
        raise RuntimeError("argon2-cffi not installed")
    return _ph.hash(password)


def _verify_password(password_hash: str, password: str) -> bool:
    if _ph is None:
        return False
    try:
        return _ph.verify(password_hash, password)
    except Exception:
        return False


def _set_session_cookie(response: Response, token: str, request: Request) -> None:
    is_https = (
        settings.public_base_url.startswith("https://")
        or request.headers.get("x-forwarded-proto") == "https"
        or request.url.scheme == "https"
    )
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=ABSOLUTE_SECONDS,
        httponly=True,
        # Lax (not Strict): the cookie must survive the top-level redirect back
        # from an OAuth provider (e.g. Google → /connections). Lax still blocks
        # cross-site POST/subresource sends, so CSRF protection is intact.
        samesite="lax",
        secure=is_https,
    )


# ── Schemas ──────────────────────────────────────────────────────────────────

class SignupRequest(BaseModel):
    name:        str
    email:       str
    password:    str
    invite_code: str


class LoginRequest(BaseModel):
    email:    str
    password: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password:     str


class PersonInfo(BaseModel):
    id:          str
    name:        str
    email:       str | None
    role:        str
    is_active:   bool
    mfa_enabled: bool = False


# ── Helpers ───────────────────────────────────────────────────────────────────

async def _load_session_person(request: Request, db) -> Person | None:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    try:
        redis = await get_redis()
        pid   = await validate_session(redis, token)
        if not pid:
            return None
        result = await db.execute(select(Person).where(Person.id == pid))
        person = result.scalar_one_or_none()
        if person is None or not person.is_active:
            return None
        return person
    except Exception:
        return None


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("/signup")
@_limiter.limit("5/minute")
async def signup(body: SignupRequest, response: Response, request: Request, db: DB):
    """Create a new account. Requires signups enabled + a valid DB invite code or env SIGNUP_CODE."""
    from datetime import datetime, timezone
    from api.models.invites import InviteCode
    from api.routes.v1.invites import hash_invite_code, is_signups_globally_enabled

    if not await is_signups_globally_enabled(db):
        raise HTTPException(status_code=403, detail="signup_disabled")

    now = datetime.now(timezone.utc)
    code_ok = False
    matched_invite: InviteCode | None = None
    invite_used: InviteCode | None = None

    # 1. Check DB invite codes first (supports expiry, max_uses, revocation).
    if body.invite_code.strip():
        code_hash = hash_invite_code(body.invite_code)
        matched_invite = (
            await db.execute(select(InviteCode).where(InviteCode.code_hash == code_hash))
        ).scalar_one_or_none()
        if matched_invite is not None:
            not_revoked = matched_invite.revoked_at is None
            not_expired = matched_invite.expires_at is None or matched_invite.expires_at > now
            has_uses = matched_invite.use_count < matched_invite.max_uses
            if not_revoked and not_expired and has_uses:
                code_ok = True
                invite_used = matched_invite

    # 2. Fallback to legacy env SIGNUP_CODE for backwards compatibility.
    if not code_ok and settings.signup_code:
        if secrets.compare_digest(body.invite_code, settings.signup_code):
            code_ok = True

    if not code_ok:
        raise HTTPException(status_code=403, detail="invalid_invite_code")

    if len(body.password) < 12:
        raise HTTPException(status_code=400, detail="Password must be at least 12 characters")

    name = body.name.strip()
    if not name or len(name) > 100:
        raise HTTPException(status_code=400, detail="Name must be between 1 and 100 characters")

    email = body.email.strip().lower()
    if not email or "@" not in email or len(email) > 254:
        raise HTTPException(status_code=400, detail="Invalid email address")

    # Check uniqueness
    existing = await db.execute(select(Person).where(Person.email == email))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="email_taken")

    if invite_used is not None:
        # Only count the invite when it was actually the code that authorised
        # signup — the legacy env SIGNUP_CODE must not burn a DB invite's uses.
        # Claim a use atomically so concurrent signups cannot exceed max_uses.
        claim = await db.execute(
            update(InviteCode)
            .where(
                InviteCode.id == invite_used.id,
                InviteCode.revoked_at.is_(None),
                or_(InviteCode.expires_at.is_(None), InviteCode.expires_at > now),
                InviteCode.use_count < InviteCode.max_uses,
            )
            .values(use_count=InviteCode.use_count + 1)
            .returning(InviteCode.id)
        )
        if claim.scalar_one_or_none() is None:
            await db.rollback()
            raise HTTPException(status_code=403, detail="invalid_invite_code")

    person = Person(
        id=uuid4(),
        name=name,
        email=email,
        password_hash=_hash_password(body.password),
        role="user",
    )
    db.add(person)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="email_taken")
    await db.refresh(person)

    # Give the new account the default SMS sender allowlist — migration 0027
    # only seeded people who existed at the time, and the Android client
    # forwards nothing when the server returns an empty sender list.
    from api.repos import sms_sender_rules as sms_sender_rules_repo
    await sms_sender_rules_repo.ensure_defaults(db, person.id)

    redis = await get_redis()
    token = await create_session(redis, person.id)
    _set_session_cookie(response, token, request)
    return PersonInfo(id=str(person.id), name=person.name, email=person.email, role=person.role, is_active=person.is_active)


@router.post("/login")
@_limiter.limit("10/minute")
async def login(body: LoginRequest, response: Response, request: Request, db: DB):
    email = body.email.strip().lower()
    result = await db.execute(select(Person).where(Person.email == email))
    person = result.scalar_one_or_none()

    # Generic error — no user enumeration
    _bad = HTTPException(status_code=401, detail="Invalid email or password")

    if not person or not person.password_hash:
        raise _bad
    if not _verify_password(person.password_hash, body.password):
        raise _bad
    if not person.is_active:
        raise HTTPException(status_code=403, detail="account_disabled")

    from api.models.sure_advanced import UserMfa

    mfa_row = (
        await db.execute(select(UserMfa).where(UserMfa.person_id == person.id))
    ).scalar_one_or_none()
    redis = await get_redis()
    if mfa_row and mfa_row.is_enabled:
        challenge = secrets.token_urlsafe(32)
        await redis.setex(f"mfa_challenge:{challenge}", 300, str(person.id))
        return {"mfa_required": True, "challenge_token": challenge}

    token = await create_session(redis, person.id)
    _set_session_cookie(response, token, request)
    return PersonInfo(id=str(person.id), name=person.name, email=person.email, role=person.role, is_active=person.is_active, mfa_enabled=False)


@router.post("/logout")
async def logout(request: Request, response: Response):
    token = request.cookies.get(COOKIE_NAME)
    if token:
        redis = await get_redis()
        await invalidate_session(redis, token)
    response.delete_cookie(COOKIE_NAME)
    return {"ok": True}


@router.post("/change-password")
async def change_password(body: ChangePasswordRequest, request: Request, response: Response, db: DB):
    """Change password for the currently logged-in account and rotate the session."""
    person = await _load_session_person(request, db)
    if not person:
        raise HTTPException(status_code=401, detail="Authentication required")

    if not person.password_hash or not _verify_password(person.password_hash, body.current_password):
        raise HTTPException(status_code=401, detail="Current password is incorrect")

    if len(body.new_password) < 12:
        raise HTTPException(status_code=400, detail="Password must be at least 12 characters")

    person.password_hash = _hash_password(body.new_password)
    await db.commit()

    old_token = request.cookies.get(COOKIE_NAME)
    try:
        redis = await get_redis()
        if old_token:
            await invalidate_session(redis, old_token)
        new_token = await create_session(redis, person.id)
        _set_session_cookie(response, new_token, request)
    except Exception:
        pass
    return {"ok": True}


@router.get("/me", response_model=PersonInfo | None)
async def get_me(request: Request, db: DB):
    person = await _load_session_person(request, db)
    if not person:
        return None
    from api.models.sure_advanced import UserMfa

    mfa_row = (
        await db.execute(select(UserMfa).where(UserMfa.person_id == person.id))
    ).scalar_one_or_none()
    return PersonInfo(
        id=str(person.id),
        name=person.name,
        email=person.email,
        role=person.role,
        is_active=person.is_active,
        mfa_enabled=bool(mfa_row and mfa_row.is_enabled),
    )
