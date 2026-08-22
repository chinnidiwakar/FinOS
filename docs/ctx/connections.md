# Connections (per-profile OAuth connectors) context

Lets each profile connect its own external service (Google/Gmail today) from the
**Connections** page (`/connections`) — Connect + per-account auto-sync toggle,
in the style of Claude connectors. Generic by design: a new provider is mostly a
new entry in the provider registry.

## Flow (Authorization Code)

```
Connect button → GET /v1/connections/{provider}/authorize  (PersonID dep)
    → generate random `state`, store state→person_id in Redis (TTL 600s)
    → return Google consent URL (access_type=offline, prompt=consent)
browser → Google consent → redirect to
GET /v1/connections/{provider}/callback?code&state   (NO auth dep)
    → look up state in Redis → person_id  (cookie is NOT trusted here)
    → exchange code for tokens (httpx POST to token_uri)
    → GmailClient.get_profile_email() → connected mailbox address
    → repo.upsert (tokens Fernet-encrypted) → 302 to /connections?connected=google
```

**Why state-in-Redis, not the cookie:** the callback is a top-level redirect
*from* `accounts.google.com`, so the SameSite=strict `finos_session` cookie is
not reliably sent. Identity therefore rides in `state` (written during
`authorize`, when the session *is* present).

## Scheduler safety under multiple workers

The API runs `uvicorn --workers N`; each worker has its own in-memory
`AsyncIOScheduler`, so every interval job would otherwise fire N times per tick.
All scheduled jobs are wrapped with `api/core/scheduler.py::locked(name, fn, ttl)`,
a Redis `SET NX EX` lock (`finos:joblock:<name>`) released via a compare-and-del
Lua script. Only one worker runs a given tick; it fails open if Redis is down.
Applies to `gmail_ingest`, `ingestion_queue`, and `nightly_categorization`.

## Visibility / debugging parser misses

`email_messages` records every email the poller touches, with `sender` + `subject`
(migration 0009) and a `status`: `inserted` / `merged` / `duplicate` /
`already_processed` / `skipped` (parse returned nothing) / `unresolved_account`
/ `error`. `GET /v1/connections/messages?limit=N` (person-scoped) returns the
recent log; the Connections page renders it as an **Email activity** table.
Because the poll query only fetches known bank-alert senders, a `skipped` or
`unresolved_account` row is almost always a parser gap worth fixing in
`parsers/email_parser.py`. (Note: skipped/processed mail is labelled
`finos/processed`, so re-processing after a parser fix needs the
`email_messages` row + Gmail label cleared.)

## Ingestion is connection-driven

`api/services/email_ingest.py::run_email_ingest_job` (APScheduler, every 5 min)
iterates `repo.list_active_by_provider("google")` — every active, auto-syncing
connection across all profiles — and runs the per-message loop with that
connection's `person_id`. Per-connection failures are isolated and recorded as
`status='error'` + `last_error`; success updates `last_synced_at`.
`sync_connection()` is shared with the `POST /{id}/sync` ("Sync now") route.

## Token storage & encryption

- `connections` table (migration 0008). `refresh_token` / `access_token` are
  **Fernet-encrypted** via `api/core/crypto.py` (key = `ENCRYPTION_KEY`).
- `api/repos/connections.py` is the encryption boundary + the `person_id`
  scoping enforcement point. Never read token columns raw; use
  `refresh_token_of()` / `access_token_of()`.

## Provider registry

`api/services/connections/providers.py` — `PROVIDERS` dict. Each `Provider` has
auth/token/revoke URIs, scopes, a `capability` tag, and lazy client-id/secret
accessors. Adding a provider = new entry + a capability handler.

## Google Cloud Console (one-time, manual)

The legacy `GMAIL_*` creds are a **Desktop** OAuth client. The web Connect flow
needs a **Web application** client. Register authorized redirect URIs:

- `https://finos.arunsharma.me/api/v1/connections/google/callback`
- `http://localhost:3000/api/v1/connections/google/callback`

Put its id/secret in `GOOGLE_OAUTH_CLIENT_ID` / `GOOGLE_OAUTH_CLIENT_SECRET`
(default to `GMAIL_*` if unset). Refresh tokens are bound to the issuing client —
the seeded legacy (Desktop) token will flip to `status='error'` under a Web
client; just click **Connect** once to re-issue a web token.

## Migrating the existing global mailbox

`scripts/seed_gmail_connection.py` imports the `GMAIL_*` env creds into an active
google connection for the oldest person, so ingestion has zero gap. Idempotent.

## Key files

| File | Purpose |
|---|---|
| `api/core/crypto.py` | Fernet encrypt/decrypt for tokens at rest |
| `api/services/connections/providers.py` | Provider registry |
| `api/services/connections/oauth.py` | Authorize URL / token exchange / revoke (httpx) |
| `api/models/connections.py` · `api/repos/connections.py` | ORM + person-scoped repo |
| `api/routes/v1/connections.py` | list / authorize / callback / patch / delete / sync |
| `api/schemas/connections.py` | response/request models |
| `migrations/versions/20260607_0008_connections.py` | `connections` table + email_messages dedup fix |
| `migrations/versions/20260607_0009_email_message_sender_subject.py` | `sender`/`subject` on email_messages (ingest log) |
| `api/core/scheduler.py` | `job_lock` / `locked` — one-worker-per-tick Redis lock |
| `web/app/connections/page.tsx` · `connection-card.tsx` | UI |
| `scripts/seed_gmail_connection.py` | one-time legacy creds → connection row |

## Env vars

```
ENCRYPTION_KEY=           # Fernet key — REQUIRED to store/read tokens
GOOGLE_OAUTH_CLIENT_ID=   # Web OAuth client (defaults to GMAIL_CLIENT_ID)
GOOGLE_OAUTH_CLIENT_SECRET=
PUBLIC_BASE_URL=http://localhost:3000   # prod: https://finos.arunsharma.me
```

## Adding a new provider (sketch)

1. Add a `Provider` entry to `PROVIDERS` (+ creds accessor in `_CLIENT_CREDS`).
2. Map its `capability` to an ingest/sync handler (see `gmail_ingest`).
3. The routes, repo, encryption, and UI cards are already generic.

## IndMoney (`indmoney_networth_sync`)

Second provider (2026-08-06), automates the previously Claude-conversation-only
US-stock sync (`docs/ctx/investments.md`'s manual `networth_holdings` workflow)
with **zero LLM involvement** — a daily backend job authenticates and calls
IndMoney's own remote MCP server directly.

- **IndMoney runs a real, standalone MCP server** at `https://mcp.indmoney.com/mcp`
  with a standard OAuth 2.1 + PKCE authorization server
  (`https://mcp.indmoney.com/.well-known/oauth-authorization-server`) —
  confirmed live: it supports **RFC 7591 dynamic client registration**
  (`POST /register`, no allowlist despite the product page's "works with every
  flavour of Claude" marketing copy) and a `refresh_token` grant.
- **Client credential is app-wide, not per-connection** — registered *once*
  via `POST https://mcp.indmoney.com/register` with both the prod and local
  callback `redirect_uris`, stored as `INDMONEY_OAUTH_CLIENT_ID`/`_SECRET` env
  vars, same role as `GOOGLE_OAUTH_CLIENT_ID`/`_SECRET`. No schema changes
  needed for this — it slots into the existing `_CLIENT_CREDS` pattern.
- **PKCE**: `Provider.use_pkce` (new field, default `False`, only set on
  `indmoney`) — `oauth.build_authorize_url()` now returns
  `(url, code_verifier)`; the verifier rides alongside `person_id` in the
  `state`→Redis JSON blob (was a bare UUID string) and is passed into
  `oauth.exchange_code()` on the callback.
- **Token refresh, not caching**: the sync job calls
  `oauth.refresh_access_token()` immediately before every use — no
  `access_token`/`token_expires_at` persistence needed at daily cadence.
  Whatever `refresh_token` comes back on each refresh is re-persisted via
  `repo.upsert()`, since providers may rotate it on every use (not confirmed
  IndMoney-specific, but standard OAuth practice — treat defensively).
- **`external_account` is a fixed `"indmoney"` constant**, not `None` — unlike
  Gmail there's no natural connected-account identifier to resolve, and
  Postgres treats `NULL != NULL` in the `(person_id, provider,
  external_account)` unique constraint, so `None` would silently duplicate the
  row on every reconnect instead of updating it.
- **No HTTP round-trip through `POST /v1/sync/indmoney-us`** — the job
  (`api/services/indmoney_networth_sync.py::sync_indmoney_connection`) calls
  `sync/indmoney_sync.py::sync_indmoney_us_stocks()` directly in-process with
  its own DB session, exactly like `run_gold_price_job`/`run_email_ingest_job`.
  That HTTP route (`mcp_token`-authed) stays as-is for the existing manual/
  conversational path.
- MCP client: `api/services/indmoney_mcp.py`, plain `mcp` SDK
  (`mcp.client.streamable_http`), calls the `networth_holdings` tool with
  `asset_type="US_STOCK"` — the same tool the manual workflow uses.
- Scheduled `indmoney_networth` job, 03:10 UTC (`api/main.py`), shares
  `sync_indmoney_connection` with the manual "Sync Now" button
  (`api/routes/v1/connections.py::sync_now`, dispatches on `conn.provider`).
- **One-time setup remaining**: add `INDMONEY_OAUTH_CLIENT_ID`/`_SECRET` to
  the VPS env and redeploy, then visit `/connections` and click **Connect**
  under IndMoney once (real login: mobile/OTP/MPIN + consent) — from then on
  the cron job runs unattended.
- Scope: US stocks only. NPS/PPF/MF flow through the same IndMoney MCP
  session and could reuse this exact connection later (`sync_indmoney_mf`/
  `_nps`/`_ppf` already exist in `sync/indmoney_sync.py`) — not built yet.
