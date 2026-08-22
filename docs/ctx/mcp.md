# MCP server context

Phase 0 of `docs/plans/mcp-server.md` — read-only agent access to one
person's FinOS data (net worth, spend, transactions, bills, investments,
recurring, reconciliation), shipped 2026-07-11. Phase 1 (remote OAuth
connector for claude.ai) shipped 2026-07-24 — see the section below. Setup
instructions live in `api/mcp/README.md`; this doc is the durable "how it
works" reference.

## Why a separate process, not an in-process import

The original plan draft assumed the MCP server could import `api/repos/*`
directly (same process as the API, one DB round trip saved). That's wrong in
practice: FastAPI's Postgres connection is Docker-internal-only in prod
(`docs/ctx/deploy.md` — port 8000 not exposed, port 5432 loopback-only), so a
local stdio MCP process on a laptop has no way to reach it directly. The
server is instead a **pure HTTP client** of the already-running FastAPI app —
every tool call is one `GET /v1/*` request, same as the web app makes, just
with a different auth header. This also means zero business logic lives in
`api/mcp/` — every query answer comes from an existing route handler.

## Why an isolated venv (`api/mcp/.venv`, not `api/.venv`)

The `mcp` Python SDK pulls in `sse-starlette`, which requires
`starlette>=0.49`; FastAPI 0.115.5 pins `starlette<0.42,>=0.40`. Installing
`mcp` into the API's venv silently upgrades starlette/pydantic and breaks
FastAPI import (`pip install mcp[cli]` mid-session did exactly this — caught
immediately by `from api.main import app` failing, fixed by reinstalling the
pinned versions and moving `mcp` to its own venv). `api/mcp/requirements.txt`
is intentionally **not** merged into `api/requirements.txt` for this reason.
Since the server never imports `api/*`, there's no cost to keeping them
separate.

## Auth: mcp_token (`persons.mcp_token`, migration 0021)

Same shape as `persons.sms_ingest_token` (migration 0012) — a lazily-minted,
per-person opaque bearer token, `_new_token()` shared between both in
`api/repos/persons.py`. Sent as `Authorization: Bearer <token>` on every
request; `api/core/deps.py::get_person_id` resolves it directly to a person,
**no separate identity parameter** — an `X-Person-ID` header sent alongside
an `mcp_token` is ignored. This was the whole reason for minting a
per-person token in the first place: a credential meant to sit in a local
MCP config file long-term needed to resolve identity on its own, not trust
a caller-supplied header. (A now-removed legacy global `api_key` +
`X-Person-ID` fallback used to do exactly that — trust whatever
`X-Person-ID` said — and was deleted 2026-08-17 as a dead, never-configured
bypass; see CLAUDE.md's changelog.) Deps auth priority, in order: session
cookie → `mcp_token` bearer → 401.

Managed via `GET /v1/mcp/token` (mint) / `POST /v1/mcp/token/rotate`
(session-authed, mirrors `/v1/ingest/sms/token`), surfaced in
Settings → MCP Access (`web/app/(app)/settings/mcp-access-card.tsx`).

## Audit trail: `audit_events`, not a new table

Every request authenticated via `mcp_token` writes one row to the existing
`audit_events` table (`api/models/audit.py`) — that table existed before
this feature but had **zero writers anywhere in the codebase**; this is its
first real use. `api/repos/audit.py::log_mcp_call()` writes
`event_type="mcp_call"`, `actor="mcp"`, `payload={"method", "path"}`,
`person_id`. No new table, no new UI page yet — query it directly if you
need to check what an agent has been asking (`SELECT * FROM audit_events
WHERE event_type='mcp_call' ORDER BY created_at DESC`). A dedicated
Activity-page surface is a natural follow-on but wasn't built in Phase 0.

## Tool surface (`api/mcp/server.py`)

8 read-only tools, each a thin wrapper over one existing route:
`get_dashboard_summary`, `get_investments_portfolio`, `search_transactions`,
`get_spend_summary`, `get_spend_breakdown`, `get_bills` (combines
`GET /bills` + `GET /bills/summary`, with client-side `display_status`
filtering since the route only filters by `kind`), `get_recurring_series`,
`get_reconciliation_bridge`. No write tools — deliberately out of scope for
Phase 0, see the plan doc's non-goals.

## Key files

| File | Purpose |
|---|---|
| `api/mcp/server.py` | FastMCP stdio server, httpx client against the API |
| `api/mcp/requirements.txt` | Isolated deps (`mcp[cli]`, `httpx`) |
| `api/mcp/README.md` | Setup instructions |
| `api/repos/persons.py` | `get_by_mcp_token` / `ensure_mcp_token` / `rotate_mcp_token` |
| `api/repos/audit.py` | `log_mcp_call` |
| `api/core/deps.py` | `get_person_id` — mcp_token resolution + audit write |
| `api/routes/v1/mcp.py` | `GET /v1/mcp/token`, `POST /v1/mcp/token/rotate` |
| `migrations/versions/20260711_0021_mcp_token.py` | `persons.mcp_token` column |
| `web/app/(app)/settings/mcp-access-card.tsx` | Settings UI |
| `tests/api/test_mcp_token.py` | Token repo + HTTP-layer person-scoping tests |

## Phase 1 — remote OAuth connector for claude.ai (shipped 2026-07-24)

Lets claude.ai register FinOS as a remote custom MCP connector (same shape
as the Groww/IndMoney connectors), via a real OAuth 2.1 authorization server
— dynamic client registration (RFC 7591) + PKCE + revocation. Not deployed
to prod yet at time of writing; see CLAUDE.md's changelog entry for what a
`make deploy-mcp-oauth` needs before it's safe to run.

**Why a second sidecar, not the main FastAPI app**: the `mcp` SDK's
`sse-starlette` dependency needs `starlette>=0.49`; FastAPI 0.115.5 needs
`starlette<0.42`. Same conflict Phase 0 avoided by using an isolated venv —
Phase 1 avoids it by using a second isolated **container**, `mcp-oauth`
(`infra/docker/mcp.Dockerfile`, `api/mcp/requirements-server.txt`), rather
than trying to merge dependencies into `api/requirements.txt`. Unlike Phase
0's stdio server, this one *does* import `api.repos.*`/`api.core.*` directly
(verified fastapi-free at runtime) since it's a long-running server in the
same Docker network as Postgres/Redis, not a laptop-local subprocess.

**The SDK does most of the OAuth-server work**: `mcp.server.auth` ships a
full RFC 7591/8414/PKCE/revocation implementation behind an
`OAuthAuthorizationServerProvider` Protocol (~8 methods). `FinOSOAuthProvider`
(`api/mcp/oauth_provider.py`) implements it; `api/mcp/http_server.py` wires
it into `FastMCP(auth=AuthSettings(...), auth_server_provider=...)` and
serves `streamable_http_app()` via uvicorn on port 8010.

**Two storage tiers**: short-lived, single-use state (the pending-consent
bundle, the authorization code) lives in Redis with a short TTL — same
instinct as `connections.py`'s `finos:oauth_state:*` for the Google OAuth
*client* flow. Persistent, revocable grants (`mcp_oauth_clients`,
`mcp_oauth_grants` — migration `0023`) live in Postgres, since Settings →
Connected Apps needs to list/revoke them after the fact. Refresh-token
exchanges rotate a grant's token columns in place rather than inserting a
new row.

**Token bridge — the key design decision**: the OAuth access token claude.ai
holds is never used to call `/v1/*` directly. At token-mint time, the
provider calls the existing `api.repos.persons.ensure_mcp_token` to
guarantee that person's Phase 0 `mcp_token` exists, and the actual tool
calls (`api/mcp/tools.py`, shared verbatim with the Phase 0 stdio server)
resolve the OAuth access token → grant → that person's `mcp_token`, then
make the exact same `httpx` call to `api:8000/v1/*` Phase 0 already makes.
The two credentials stay independently revocable — disconnecting claude.ai
in Settings never force-rotates a laptop's local `.mcp.json` token.

**Consent flow**: `authorize()` stores the SDK-validated `AuthorizationParams`
under an opaque `request_id` in Redis and redirects to
`{public_base_url}/mcp-connect?request_id=...` (a new page, protected by the
existing session-cookie middleware). That page and its approval POST
(`api/routes/v1/mcp.py`'s `/oauth/pending/*` routes, which duplicate a small
Redis schema contract rather than importing `oauth_provider.py` — that
module needs the `mcp` SDK, which this main API container doesn't and
shouldn't have) only ever handle the opaque id, never re-parse
`client_id`/`redirect_uri`/`code_challenge` from the browser.

**Discovery**: the real MCP client flow is protected-resource-first — an
unauthenticated hit on `/mcp` gets a 401 with a `WWW-Authenticate:
resource_metadata="..."` hint pointing at
`/.well-known/oauth-protected-resource/mcp` (RFC 9728), which lists
`authorization_servers`, which is *then* fetched at
`/.well-known/oauth-authorization-server` (RFC 8414). `web/next.config.ts`
proxies both (plus a bare `/.well-known/oauth-protected-resource` fallback)
to the sidecar, same pattern as the existing `/api/:path*` rewrite — no
nginx changes needed, since nginx already forwards every path to Next.js.

**Reserved root paths**: `/authorize`, `/token`, `/register`, `/revoke` are
also proxied to the sidecar and exempted from `middleware.ts`'s session
gate — the `mcp` SDK's `create_auth_routes()` hardcodes these as module
constants (`AUTHORIZATION_PATH`/`TOKEN_PATH`/`REGISTRATION_PATH`/
`REVOCATION_PATH` in `mcp/server/auth/routes.py`) relative to
`AuthSettings.issuer_url`, which is the bare public origin here, not
`/mcp`-scoped. Found live: the first deploy only proxied `/mcp` +
`.well-known/*`, so the metadata correctly advertised
`https://finos.arunsharma.me/authorize` etc. but nothing actually served
those paths — a real client's registration/token requests would have
404'd (or hit the login redirect). Don't add a top-level FinOS app route
named `authorize`/`token`/`register`/`revoke` — these four names are
reserved for the OAuth protocol surface.

**Testing boundary**: `api/repos/mcp_oauth.py` and the consent/grants HTTP
routes (`tests/api/test_mcp_oauth_repo.py`, `test_mcp_oauth_routes.py`) run
in the main suite — zero `mcp` SDK dependency. `oauth_provider.py`'s
Protocol-method-level tests (`api/mcp/tests/`) need the `mcp` SDK and run
separately: `api/mcp/.venv/bin/pip install -r api/mcp/requirements-dev.txt`
then `api/mcp/.venv/bin/pytest api/mcp/tests/`.

**Key files**

| File | Purpose |
|---|---|
| `api/mcp/oauth_provider.py` | `FinOSOAuthProvider` — the OAuthAuthorizationServerProvider Protocol impl |
| `api/mcp/http_server.py` | FastMCP + AuthSettings + uvicorn entrypoint for the sidecar |
| `api/mcp/tools.py` | The 8 tool functions, shared with Phase 0's `server.py` |
| `api/repos/mcp_oauth.py` / `api/models/mcp_oauth.py` | `mcp_oauth_clients` / `mcp_oauth_grants` |
| `api/routes/v1/mcp.py` | `/oauth/pending/*` (consent) + `/oauth/grants/*` (Settings) routes |
| `web/app/(app)/mcp-connect/page.tsx` | Consent UI |
| `web/app/(app)/settings/mcp-connected-apps-card.tsx` | Settings → Connected Apps |
| `infra/docker/mcp.Dockerfile`, `api/mcp/requirements-server.txt` | Sidecar image |
| `migrations/versions/20260724_0023_mcp_oauth_server.py` | New tables |
