# Auth context

## Session flow
`/signup` (with invite code) → session created immediately → logged in
`/login` (email + password) → `POST /v1/auth/login` → Redis session → `finos_session` cookie

## API auth priority (`api/core/deps.py`)
1. `finos_session` cookie → `validate_session(redis, token)` → person_id
2. `Authorization: Bearer <mcp_token>` → per-person MCP token (agents/scripts); token alone resolves the person
3. 401

## Session config (`api/core/session.py`)
- Cookie: `finos_session`
- Redis key: `finos:session:<token>`
- Payload: `{person_id, created_at, last_active}` — no acting_as
- Idle timeout: 24 hours (sliding)
- Absolute timeout: 30 days
- If Redis restarts → all sessions lost, users must re-login

## Roles
- `admin` — first person seeded; can manage users via Settings → Users card
- `user` — can only manage own account

No profile-switching / impersonation — removed in 2026-06-07 auth revamp.

## Key endpoints
- `POST /v1/auth/signup`         — invite-code gated; creates account + session; 5/min per client IP
- `POST /v1/auth/login`          — email+password; rate limited 10/min per client IP
- `POST /v1/auth/logout`         — invalidate session
- `POST /v1/auth/change-password` — requires current session + current_password; 5/min per client IP
- `POST /v1/mfa/setup|enable|disable` — 5/min per client IP
- `POST /v1/mfa/verify-login`    — 10/min per client IP
- `GET  /v1/auth/me`             — returns `{id, name, email, role, is_active}`
- `GET  /v1/persons`             — admin: list all users
- `PATCH /v1/persons/{id}`       — admin: toggle `is_active`

## Rate limiting (`api/core/rate_limit.py`)
- One shared slowapi `Limiter` (imported by `api/main.py`, `auth.py`, `mfa.py`)
  backed by `RATE_LIMIT_STORAGE_URI`, defaulting to `REDIS_URL`; fails open
  (`swallow_errors=True`) if Redis is unavailable.
- Client IP: `X-Forwarded-For` / `X-Real-IP` are trusted only when the TCP peer
  is inside `TRUSTED_PROXIES` (comma-separated IP/CIDR). XFF is walked
  right-to-left past trusted hops; malformed hops fall back to the last trusted
  hop. Direct clients cannot spoof headers.
- Production nginx must send `X-Forwarded-For $proxy_add_x_forwarded_for` and/or
  `X-Real-IP $remote_addr`, and its IP/CIDR must be in `TRUSTED_PROXIES`.
  Otherwise all users share the proxy IP's bucket.

## Invite code
Set `SIGNUP_CODE` in `.env`. Empty = signup disabled.

## Next.js middleware (`web/middleware.ts`)
Checks `finos_session` cookie. Redirects to `/login` if absent.
Public paths: `/login`, `/signup`.

## Server-side API calls (`web/lib/api/server.ts`)
`getServerApi()` reads `finos_session` from cookie store, passes as `Cookie` header to FastAPI.
`NEXT_PUBLIC_API_URL=http://api:8000` (Docker internal) for SSR fetches.
