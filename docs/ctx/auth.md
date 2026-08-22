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
- `POST /v1/auth/signup`         — invite-code gated; creates account + session
- `POST /v1/auth/login`          — email+password; rate limited 10/min per IP
- `POST /v1/auth/logout`         — invalidate session
- `POST /v1/auth/change-password` — requires current session + current_password
- `GET  /v1/auth/me`             — returns `{id, name, email, role, is_active}`
- `GET  /v1/persons`             — admin: list all users
- `PATCH /v1/persons/{id}`       — admin: toggle `is_active`

## Invite code
Set `SIGNUP_CODE` in `.env`. Empty = signup disabled.

## Next.js middleware (`web/middleware.ts`)
Checks `finos_session` cookie. Redirects to `/login` if absent.
Public paths: `/login`, `/signup`.

## Server-side API calls (`web/lib/api/server.ts`)
`getServerApi()` reads `finos_session` from cookie store, passes as `Cookie` header to FastAPI.
`NEXT_PUBLIC_API_URL=http://api:8000` (Docker internal) for SSR fetches.
