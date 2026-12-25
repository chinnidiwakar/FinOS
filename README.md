# FinOS — Personal Finance System

A self-hosted personal finance system built for how money actually moves in
India: bank SMS alerts, statement emails, and PDF/CSV/XLSX statements all feed
one reconciled ledger, alongside investments across every major asset class.

**Source of truth:** PostgreSQL. **Active clients:** [**FinSureUI**](https://github.com/chinnidiwakar/FinSure-UI) (React/Vite web app), [**FinSureMobile**](https://github.com/chinnidiwakar/FinSureMobile) (Android Compose client), and a read-only MCP server for AI-agent access. *(Legacy `web/` and `android-app/` remain in this repo temporarily and are planned for retirement.)*

---

## What it does

| Feature | Status |
|---|---|
| Bank SMS ingestion (real-time, on-device forwarding + retry queue) | ✅ Live |
| Gmail statement/bill email ingestion (OAuth, auto-parsed) | ✅ Live |
| Upload bank/CC statements → auto-categorize → dashboard | ✅ Live |
| Cross-source dedup + **Duplicate Merge Review Queue** (±3 days, `max(₹100, 5%)`) | ✅ Live |
| Multi-profile (family members, **Invite Codes UI** + global signup kill-switch) | ✅ Live |
| **TOTP MFA** (`pyotp`, 8 single-use recovery codes, Redis login challenge) | ✅ Live |
| Investment portfolio — stocks, ETFs, MFs, US stocks, NPS, PPF, EPF, gold | ✅ Live |
| **Budgets**, **Savings Goals & Account Pledges**, **Tags**, **Transaction Splits**, **Receipt Attachments** | ✅ Live |
| **Loans / EMI Tracker** (reducing-balance EMI + amortization schedule) | ✅ Live |
| **Retirement / FIRE Planner** (inflation-adjusted accumulation & drawdown) | ✅ Live |
| Spend analysis with category drill-down & **Account Sparklines** | ✅ Live |
| Recurring subscription/EMI detection + **Price-Change Alerts** | ✅ Live |
| Bill tracking with due-date reminders + auto-reconciliation | ✅ Live |
| Insurance policies, premiums & **HDFC ERGO / LIC PDF** parsing + document verification | ✅ Live |
| Bank-balance reconciliation (income vs. tracked spend bridge) | ✅ Live |
| Rule-based + LLM categorization + **Rule Dry-Run Preview** | ✅ Live |
| **Full ZIP Backup Export & Idempotent Restore/Import** | ✅ Live |
| **Web Push Notifications** (optional VAPID + `pywebpush`) | ✅ Live |
| Per-profile auth (Argon2id passwords, Redis sessions) | ✅ Live |
| MCP server — read-only agent access (Claude Code / Desktop + remote OAuth) | ✅ Live |
| Investment connectors — Groww, MFCentral, IndMoney, Zerodha Kite (web + mobile deep-link) | ✅ Live |

---

## Architecture

```
[Bank SMS]   [Gmail]   [Statement Upload]      [Groww / MFCentral / IndMoney]
     │           │             │                          │
     ▼           ▼             ▼                          ▼
     └───────────┴─────────────┘                   [Connector Sync]
                 ▼                                         │
          [Parsers + Matcher]                              │
        (dedup across sources)                             │
                 │                                          │
                 └──────────────────┬───────────────────────┘
                                    ▼
                          [PostgreSQL 16]  ◄──── source of truth
                                    │
                 ┌──────────────────┼──────────────────┐
                 ▼                  ▼                  ▼
            [FastAPI]         [Scheduler]         [Redis Queue]
                 │            (APScheduler)
                 ▼
      ┌──────────┴──────────┐
      ▼                     ▼
[Next.js Web]      [KMP Mobile: Android/iOS]
      │
      ▼
[MCP Server] ← read-only agent access
```

**Stack:**

| Layer | Choice |
|---|---|
| Database | PostgreSQL 16 + pgcrypto |
| Backend | Python 3.12, FastAPI, SQLAlchemy 2, Pydantic v2 |
| Migrations | Alembic |
| Web | Next.js 15 (App Router), TypeScript, Tailwind, shadcn/ui, Recharts |
| Mobile | Kotlin Multiplatform + Compose Multiplatform (Android, iOS) |
| Cache / Queue | Redis 7 |
| Auth | Argon2id passwords + Redis sessions (24h idle / 30-day absolute) |
| Categorization | Rule engine + LLM fallback (batched, cheap model) |
| Encryption at rest | Fernet (OAuth tokens, connector credentials) |
| Jobs | APScheduler (in-process) |
| Containers | Docker Compose |
| Secrets | SOPS + age |

---

## Repository Structure

```
finos/
├── api/                     FastAPI application
│   ├── core/                Config, DB, auth deps, sessions, crypto
│   ├── models/               SQLAlchemy ORM models
│   ├── repos/                Data access layer (person_id scoped)
│   ├── routes/v1/            API endpoints
│   ├── schemas/               Pydantic request/response schemas
│   ├── services/              Business logic (categorization, bills, recurring, ingestion)
│   └── mcp/                   MCP server — read-only agent access (own isolated venv)
│
├── parsers/                 Bank statement + SMS + email parsers
│   ├── base.py               BaseParser abstract class
│   ├── *_savings*.py         Savings-account statement parsers (per bank/format)
│   ├── *_cc_*.py              Credit-card statement parsers (per bank/format)
│   ├── sms_parser.py          Bank SMS alert parsing
│   ├── email_parser.py        Transaction/statement email parsing
│   └── reference.py            Shared UPI/IMPS/NEFT reference-number extraction
│
├── sync/                    Investment connector sync services
│   ├── groww_sync.py         Groww → equity stocks + ETFs
│   ├── indmoney_sync.py      IndMoney → MFs, US stocks, NPS
│   └── mfcentral_sync.py     MFCentral → mutual fund holdings
│
├── migrations/              Alembic migrations
├── web/                     Next.js 15 frontend (App Router)
├── android-app/finos-kmp/   Kotlin Multiplatform mobile app (Android + iOS)
├── scripts/                 CLI tools (seeding, validation, one-off backfills)
├── tests/                   pytest + golden-file parser tests
├── infra/
│   ├── compose/              Docker Compose (dev + prod)
│   ├── docker/                Dockerfiles
│   └── nginx/                  Reverse proxy config template
├── docs/ctx/                 Architecture notes per subsystem
├── ROADMAP.md                Living feature tracker
└── Makefile                  All dev + deploy commands
```

---

## Supported Data Sources

| Source | Format | Status |
|---|---|---|
| HDFC Bank (savings, credit card, combined statement, PPF) | PDF, CSV, TXT | ✅ |
| Axis Bank (savings, credit card, relationship statement) | PDF, CSV, XLSX | ✅ |
| ICICI Bank (credit card) | PDF | ✅ |
| Yes Bank (credit card) | PDF, email, SMS | ✅ |
| Kotak Mahindra Bank (savings) | PDF | ✅ |
| IDBI Bank (savings) | PDF | ✅ |
| State Bank of India (savings) | PDF | ✅ |
| SBI Card (PULSE, Cashback, and other SBI Card products) | PDF (emailed) | ✅ |
| UCO Bank (savings) | PDF | ✅ |
| Any bank — SMS alerts | Live, on-device forwarding | ✅ |
| Any bank — statement/bill emails | Gmail OAuth, auto-parsed | ✅ |
| Groww (equities, ETFs) | Connector sync | ✅ |
| MFCentral (mutual funds) | Connector sync | ✅ |
| IndMoney (US stocks, NPS, PPF) | Connector sync (MCP) | ✅ |
| Gold, EPF, manual holdings | Manual entry | ✅ |

---

## Getting Started

### Prerequisites
- [mise](https://mise.jdx.dev/) (manages Python 3.12 + Node 20)
- Docker (or [Colima](https://github.com/abiosoft/colima) for macOS)
- Homebrew (macOS — `dev_setup.sh` uses it to install `mise`/Docker if missing)
- For the Android app: JDK 21 + Android Studio (or the command-line SDK tools)

### 1. Local setup — quick path (macOS)
```bash
git clone <this-repo-url>
cd finos
bash scripts/dev_setup.sh   # or: make setup
```
This installs Python/Node via `mise`, creates `.venv`, installs API + web
deps, writes dev-only `.env` files (placeholder secrets, not for anything
public-facing), starts Postgres + Redis in Docker, runs migrations, and seeds
category rules. Safe to re-run after a `git pull`.

### 2. Local setup — manual, step by step (any OS)
Do this instead of the script on Linux, or if you want to see what each step
does:
```bash
# a. Toolchain
mise trust && mise install                # Python 3.12 + Node 20

# b. Python deps (creates .venv)
make dev-install

# c. Node deps
make init-web

# d. Env files — either:
#    - copy infra/compose/.env.example → .env and infra/compose/.env,
#      filling in your own POSTGRES_PASSWORD/REDIS_PASSWORD/SECRET_KEY/
#      ENCRYPTION_KEY (DATABASE_URL/REDIS_URL in the root .env should point
#      at 127.0.0.1, not the `db`/`redis` hostnames used inside Docker), or
#    - use encrypted secrets end-to-end:
make secrets-init && make secrets-edit && make decrypt

# e. Postgres + Redis (Docker)
make dev-db

# f. Migrate + seed category rules
PYTHONPATH=. .venv/bin/alembic upgrade head
PYTHONPATH=. .venv/bin/python scripts/seed_categories.py

# g. (Optional) seed the fictional demo account/data
export $(grep -v '^#' .env | xargs)
PYTHONPATH=. .venv/bin/python scripts/seed_demo_user.py
```

### 3. Running the app locally
```bash
make dev-api    # FastAPI on http://127.0.0.1:8000  (terminal 1)
make dev-web    # Next.js on  http://127.0.0.1:3000  (terminal 2)
```
Open `http://127.0.0.1:3000`. On first visit you'll be prompted to set a
password for your profile (or log in with the demo account from step 2g).

### Uploading statements
1. Go to **Accounts** → add your bank accounts and credit cards
2. Go to **Upload** → select the account → upload the statement file
3. Categories are applied automatically on upload

### Connecting live sources
- **Gmail**: Settings → Connections → connect Google, then statement/bill
  emails are ingested automatically. For local dev you need your own Google
  OAuth "Web application" client with `http://localhost:3000/api/v1/connections/google/callback`
  registered as an authorized redirect URI (`GOOGLE_OAUTH_CLIENT_ID`/`_SECRET`
  in `.env`; see `docs/ctx/connections.md`).
- **SMS**: install the Android app (below) and grant SMS permission — alerts
  are parsed and forwarded to `/v1/ingest/sms` in real time.
- **Investments**: Settings → Connections → connect Groww / MFCentral / IndMoney.

### 4. Mobile app — Android (local build)
The KMP app lets you configure the backend **Server URL** directly from the
login screen (tap **Server: … · Change**) or later in **Settings**. By default
it points at `http://10.0.2.2:8000` (Android emulator → `make dev-api` on your
host). You can change it at runtime to:

- `http://10.0.2.2:8000` — Android emulator talking to `make dev-api` on your host
- `http://<your-lan-ip>:8000` — a physical device on the same network
- `https://your-domain.example` — your self-hosted production instance

To change the compile-time default instead, edit `DEFAULT_SERVER_URL` in
`android-app/finos-kmp/shared/src/commonMain/kotlin/ai/arunsharma/finance/shared/auth/TokenStore.kt`.

Build & run:
```bash
cd android-app/finos-kmp
./gradlew :androidApp:installDebug   # or open the project in Android Studio
                                       # and run the `androidApp` configuration
```
Then, in the app: grant the SMS permission when prompted, log in, and copy
your per-profile SMS ingest token from **Settings** in the web app into the
app's settings screen. Requires JDK 21 (`jvmToolchain(21)` in
`androidApp/build.gradle.kts`).

Signed release APKs are built automatically by
`.github/workflows/mobile-release.yml` on every push to `main` that touches
`android-app/finos-kmp/**`, and published as a GitHub Release — versioned
from Conventional Commits. To build a signed release yourself, set
`ANDROID_RELEASE_KEYSTORE_PATH`, `ANDROID_RELEASE_KEYSTORE_PASSWORD`,
`ANDROID_RELEASE_KEY_ALIAS`, `ANDROID_RELEASE_KEY_PASSWORD` before running
`./gradlew :androidApp:assembleRelease`.

iOS (`iosApp/`) shares the same KMP core but has no distribution
certificate/provisioning configured yet — see the Roadmap below.

### 5. Deploying to a remote server (VPS)
Nothing in this repo is wired to a specific host — set `VPS`/`VPS_DIR` (top
of the `Makefile`) to point at your own server. This assumes a systemd-based
Linux VPS with Docker + the `docker compose` v2 plugin, and system nginx +
certbot handling TLS (the `web` container only publishes to
`127.0.0.1:3002`, never directly to the internet).

**One-time setup, on the VPS:**
```bash
# a. Clone the repo where deploys expect it (default /opt/finos)
ssh youruser@your-vps-ip
sudo mkdir -p /opt/finos && sudo chown $USER /opt/finos
git clone <this-repo-url> /opt/finos && cd /opt/finos

# b. Secrets — generate a real age keypair + encrypted secrets on the VPS
make secrets-init
make secrets-edit    # fill in real POSTGRES_PASSWORD / REDIS_PASSWORD /
                      # SECRET_KEY / ENCRYPTION_KEY / API keys
make decrypt          # writes infra/compose/.env

# Deploy-only values the encrypted template doesn't carry — append directly:
echo "DOMAIN=finos.yourdomain.com" >> infra/compose/.env
echo "CERTBOT_EMAIL=you@example.com" >> infra/compose/.env
```
Back up `~/.config/sops/age/keys.txt` somewhere safe — without it,
`infra/sops/secrets.yaml` is unrecoverable.

```bash
# c. Point DNS: an A record for your domain → the VPS's public IP, then wait
#    for it to propagate before requesting a cert.

# d. System nginx — base a site file on the checked-in template, but point
#    proxy_pass at the loopback port the web container publishes (3002),
#    not the Docker-internal `web:3000` hostname the template uses by default:
sudo cp infra/nginx/default.conf.template /etc/nginx/sites-available/finos.conf
sudo sed -i "s/\$DOMAIN/finos.yourdomain.com/g; s#http://web:3000#http://127.0.0.1:3002#" \
  /etc/nginx/sites-available/finos.conf
sudo ln -s /etc/nginx/sites-available/finos.conf /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx

# e. TLS — certbot rewrites the nginx config in place and installs a
#    systemd renewal timer; nothing else to configure.
sudo certbot --nginx -d finos.yourdomain.com

# f. (Optional) HTTP basic auth in front of your own login — the template
#    enables it by default:
sudo apt install -y apache2-utils   # Debian/Ubuntu; dnf install httpd-tools on Fedora/RHEL
make htpasswd                        # prompts for a username, writes /etc/nginx/.htpasswd

# g. First build + start
make prod-build
make prod-up
make prod-migrate
```

**Every deploy after that — run from your local machine, not the VPS:**
```bash
export VPS=youruser@your-vps-ip
export VPS_DIR=/opt/finos     # only if you didn't use the default

make deploy-api        # API/parser changes: pull, rebuild api, migrate, replay skipped ingests
make deploy-web        # Next.js changes: pull, rebuild web
make deploy-parser     # parser worker changes
make deploy-mcp-oauth  # MCP OAuth server changes
make deploy-migrate    # API changes + migrations, no full rebuild
make deploy            # rebuild + restart everything
```
Each target SSHes in, runs `git pull --ff-only origin main`, rebuilds only
the affected service(s), and (for API changes) re-runs Alembic migrations
and replays any SMS/email rows that were skipped since the last deploy.
`make pull-db` (run locally, with `make dev-db` up) pulls the live VPS
database down into your local dev DB.

---

## MCP Server — ask an agent about your finances

FinOS ships its own read-only [MCP](https://modelcontextprotocol.io) server, so
Claude Code or Claude Desktop can answer questions like *"what did I spend on
food this month"* or *"what bills are overdue"* directly against your live
data — no copy-pasting numbers into the chat.

**1. Get your token** — log into the web app → **Settings → MCP Access** →
copy the token (mints automatically on first view). It's a per-person secret;
treat it like a password.

**2. Install the server's isolated venv** — it deliberately does **not**
share `api/.venv` (the `mcp` SDK's dependencies conflict with FastAPI's):
```bash
python3 -m venv api/mcp/.venv
api/mcp/.venv/bin/pip install -r api/mcp/requirements.txt
```

**3. Register it** in `.mcp.json` (project-local) or `~/.claude/mcp.json`
(user-level — preferred, since it keeps your token out of a repo file):
```json
{
  "mcpServers": {
    "finos": {
      "command": "/absolute/path/to/finos/api/mcp/.venv/bin/python",
      "args": ["/absolute/path/to/finos/api/mcp/server.py"],
      "env": {
        "FINOS_MCP_TOKEN": "<your token from Settings>",
        "FINOS_API_BASE_URL": "http://localhost:8000"
      }
    }
  }
}
```
For a deployed instance instead of local dev data, point
`FINOS_API_BASE_URL` at `https://your-domain.example/api` — port 8000 itself
is Docker-internal only, not reachable directly.

**4. Restart your MCP client** so it picks up the new server, then ask it
something — e.g. *"use finos to show my net worth"*.

**Tools available:** `get_dashboard_summary`, `get_investments_portfolio`,
`search_transactions`, `get_spend_summary`, `get_spend_breakdown`,
`get_bills`, `get_recurring_series`, `get_reconciliation_bridge` — all
read-only, each backed by an existing `GET /v1/*` route (no separate
business logic). Every call is written to the `audit_events` table, so you
can always see what an agent has been asking.

There's also a Phase 1 remote MCP OAuth server (`api/mcp/oauth_provider.py`)
for connecting FinOS as a custom connector on claude.ai — PKCE, single-use
codes, tokens bound to whoever's session approved consent.

---

## Roadmap

See [ROADMAP.md](ROADMAP.md) for the detailed feature tracker.

**Phase v1 — Spend visibility** ✅ Done
Statement/SMS/email ingestion with cross-source dedup, rule + LLM categorization, spend dashboards, multi-profile auth.

**Phase v2 — Net worth & investments** ✅ Done
Investment portfolio across every asset class, net-worth trend, bank-balance reconciliation.

**Phase v3 — Bills & recurring** ✅ Done
Recurring-series detection with LLM adjudication, bill tracking with auto-reconciliation and due-date reminders.

**Phase v4 — Mobile** 🔧 In progress
Kotlin Multiplatform rewrite — Android live, iOS sharing the same Compose UI core.

**Phase v5 — FinOS Agents** 🔧 Started
- ✅ MCP server — read-only agent access, local + remote OAuth connector
- 📋 Natural language → SQL query interface
- 📋 Spending leak detector
- 📋 Goal tracker
- 📋 Monthly financial advisor

---

## Security

- Passwords: Argon2id (time_cost=3, memory=64MB)
- Sessions: random 32-byte tokens in Redis, 24h idle timeout, 30-day absolute
- Every data query is scoped by `person_id` at the repo layer
- OAuth/connector tokens encrypted at rest (Fernet), fails closed if the key is unset
- Admin role: can switch between profiles, create new profiles
- Secrets: SOPS + age encryption (never committed in plaintext)
- File uploads: 20 MB limit, extension whitelist

---

## Changelog

Everything below is relative to the **initial public release** (`696b157`).
Newest first.

### Latest migrations & optional environment variables

Recent additive migrations (run `alembic upgrade head` after pulling):
- `0034` — Typed forex fields on transactions (`fx_currency`, `fx_amount`, `fx_inr_amount`)
- `0035` — `invite_codes`, `dismissed_duplicate_pairs`, `app_settings` (`signups_enabled` toggle)
- `0036` — `budgets`, `goals`, `goal_pledges`, `tags`, `transaction_tags`, `transaction_attachments`
- `0037` — `user_mfa`, `loans`, `retirement_plans`, `web_push_subscriptions`

Optional `.env` variables for Web Push notifications:
```env
VAPID_PUBLIC_KEY=
VAPID_PRIVATE_KEY=
VAPID_SUBJECT=mailto:admin@example.com
```
*(Install `pywebpush` in the API image to dispatch live push payloads; without it `/v1/web-push/test` returns a graceful JSON message.)*

### 2026-12-25 — Sure-inspired planning, security & notification wave

- **#1–#7 Planning & ledger enrichment (`0036`):** Budgets, Savings Goals & Holding Pledges, Tags (+ `tag_id` filter on `/v1/transactions`), Transaction Splits, Receipt Attachments (`DOCUMENTS_DIR`), Recurring Price-Change Alerts, and Account Sparklines.
- **#8–#11 Ops & data safety (`0035`):** Duplicate Merge Review Queue (`GET /v1/transactions/duplicates`, merge preserving refs/notes/observations/bill links, dismiss pairs), Invite Codes UI + global `signups_enabled` toggle, Full ZIP Backup Export & Idempotent Restore, and Category Rule Dry-Run Preview.
- **#12–#15 Security & long-term planning (`0037`):** TOTP MFA (`pyotp` + 8 recovery codes + Redis login challenge), Loans / EMI Tracker (reducing-balance EMI & amortization schedule), Retirement / FIRE Planner (inflation-adjusted projection), and Web Push subscription API.
- **Parsers & connectors:** HDFC InstaAlert deposit credits (`DD-MON-YYYY`), LIC policy schedule & renewal receipt PDF parsing, resilient `pdfplumber` exception import in `parsers/insurance_pdf.py`, and Zerodha Kite `client=mobile` deep-link callback (`finsure://connections`).

### 2026-12-12 — EMI classification + ingest diagnostics

- **EMI.** The seed rule was a bare `contains "EMI"`, so HDFC's EMI-*eligible*
  purchases (the statement prefixes them with `EMI `, e.g.
  `EMI OLIVAHYDERABAD`) were classified as EMI transactions — and it also
  matched `PREMIUM`/`EMIRATES`. The rule now matches genuine EMI debits only
  (`OFFUS EMI,`, `EMI,INT NBR`, `EMI,PRIN NB`, `EMI CONVERSION`, …), and
  migration `0033` updates the existing rule and resets the misclassified
  auto-categories to needs-review. Manual and "not my money" rows are untouched.
- **Reconcile.** An unexpected mid-batch failure surfaced as a bare 500 with no
  explanation. It now returns 502 with a clear "retrying is safe" message and
  logs the traceback; a per-message failure persists its error text so the
  Activity row says why it failed. The Retry loop advances by every row the
  batch processed instead of only skipped+errors, and stops on no progress
  instead of spinning.

### 2026-12-11 — Hardening pass (audit)

Fixes from a full logic / security / visual-consistency audit. Nothing was
removed; behaviour that was wrong is corrected.

- **Statement-password overrides — silent data loss fixed.** Saving only a
  password (or only a name-on-card) no longer wipes the other saved field. The
  API now distinguishes "omitted" from "explicitly null", and Settings sends
  only the fields you filled in.
- **Account matching.** Savings statements match on a true account-number
  *suffix*, not a substring — `LIKE '%<last4>'` could book a transaction to the
  wrong account when those digits appeared mid-number.
- **CSV export safety.** Descriptions beginning with `=`, `+`, `-` or `@` are
  neutralised so an export can't become a live spreadsheet formula.
- **SMS ingest auth.** The legacy global API key is compared in constant time.
- **Spend / ledger input guards.** A malformed `month` returns 422 instead of a
  500; an unknown `txn_type_filter` is rejected instead of returning every row;
  bulk "confirm all" skips "not my money" rows; `%` and `_` in transaction
  search are treated literally.
- **Insurance premiums.** Paying a month-end premium no longer permanently
  drifts a policy's due day (e.g. 31st → 28th) after a short month.
- **Email date parsing.** ISO dates (`2026-12-10`) are no longer misread as
  `2010-12-26` by the DD-MM-YY branch.
- **UI consistency.** Android gains the missing `Refund` category colour; the
  sidebar highlights nested routes (PPF / NPS / Gold); negative net worth now
  renders as negative on the dashboard, net-worth page and chart.
- **Hardening.** Insurance document uploads are read with a 20 MB cap before
  buffering; renaming a counterparty onto an existing name returns 409, not 500.
- **Insurance query batching.** The dashboard, policy list and verification
  summary loaded provenance and members once per policy. Batched into a constant
  number of queries instead — with 12 policies the Insurance page went from
  ~53 queries to 9 (dashboard 28 → 6, list 25 → 3).

### Added since the initial release

**Parsers & ingestion**
- SBI Card credit-card PDF (PULSE / Cashback share one template) with automatic
  unlock from your DOB + card last-4
- SBI savings PDF; IDBI, Kotak and UCO savings PDFs; ICICI Amazon Pay CC PDF;
  Yes Bank CC PDF/email/SMS
- HDFC savings in both download formats — "Delimited" (CSV-style) and
  fixed-width "Text" — as separate parsers with explicit Upload labels
- HDFC CC UPI email parsing (card and savings variants) and the HDFC combined
  statement
- Gold/silver invoices — MMTC-PAMP PDF, Paytm, Zarivault v1/v2
- NPS statement PDF (Protean) and live NAV from npsnav.in
- Batched email + SMS ingestion with retry, sender allowlists, and parser-gap
  annotations in Activity

**Money model**
- "Not my money" flows: tag a transaction as lending / reimbursement / custody /
  borrowing / pass-through against a counterparty, so a friend's card spend,
  money held for a sibling, or a colleague pass-through never distorts
  income/spend — and net worth shows an adjusted "your own" figure
- New income categories: Rent Received, Honorarium/Consulting, Business/Side
  Income, Interest Income
- Net-worth history adjusted per date for counterparty balances
- Refunds netted against spend; transfers, CC payments and investments excluded
  from analytics

**Insurance**
- Insurance & Policies module: health/life/other policies, insured members,
  field-level verification with document attestation, premium schedules
  materialised into Bills, payment reconciliation, and a dashboard

**Wealth**
- Zerodha Kite Connect sync (stocks, ETFs, MFs) alongside Groww, MFCentral and
  IndMoney
- Gold/silver purchase history and P&L; ETFs split out from stocks; PPF
  statement import; forex-tagged card transactions

**Bills & reminders**
- Bill tracking with derived status, auto-reconciliation from bank/SMS/email
  payments, Amazon Pay settlement, undo, and a daily "bills due today"
  notification on Android

**Platform**
- Kotlin Multiplatform mobile app (Android live, iOS in progress) with a
  configurable server URL, per-profile SMS token, biometric unlock and daily
  notifications
- Remote MCP OAuth connector (PKCE, dynamic client registration) alongside the
  local stdio server
- Shared design system (one category-colour token, new UI primitives), PWA
  install support, a public demo account with nightly reset, and a landing page
  with GA4 analytics

---

## License

All rights reserved. This repository is shared for reference and portfolio
purposes — please reach out before reusing it in another project.
