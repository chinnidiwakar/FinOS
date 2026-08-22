# FinOS — Personal Finance System

A self-hosted personal finance system built for how money actually moves in
India: bank SMS alerts, statement emails, and PDF/CSV/XLSX statements all feed
one reconciled ledger, alongside investments across every major asset class.

**Live demo:** [finos.arunsharma.me](https://finos.arunsharma.me) — log in
with the demo credentials shown on the landing page. The demo account is
reseeded nightly with realistic, entirely fictional data.

**Source of truth:** PostgreSQL. **Clients:** Next.js web app, a Kotlin
Multiplatform mobile app (Android live, iOS in progress), and a read-only MCP
server for AI-agent access.

---

## What it does

| Feature | Status |
|---|---|
| Bank SMS ingestion (real-time, on-device forwarding) | ✅ Live |
| Gmail statement/bill email ingestion (OAuth, auto-parsed) | ✅ Live |
| Upload bank/CC statements → auto-categorize → dashboard | ✅ Live |
| Cross-source dedup (SMS + email + statement, same transaction) | ✅ Live |
| Multi-profile (family members, admin switching) | ✅ Live |
| Investment portfolio — stocks, ETFs, MFs, US stocks, NPS, PPF, EPF, gold | ✅ Live |
| Spend analysis with category drill-down | ✅ Live |
| Recurring subscription/EMI detection (rule + LLM adjudicated) | ✅ Live |
| Bill tracking with due-date reminders + auto-reconciliation | ✅ Live |
| Bank-balance reconciliation (income vs. tracked spend bridge) | ✅ Live |
| Rule-based + LLM (cheap-model, batched) categorization | ✅ Live |
| Per-profile auth (Argon2id passwords, Redis sessions) | ✅ Live |
| Android app (KMP, SMS ingestion, biometric unlock) | ✅ Live |
| iOS app (shared KMP core) | 🔧 In progress |
| MCP server — read-only agent access (Claude Code / Desktop) | ✅ Live |
| Investment connectors — Groww, MFCentral, IndMoney | ✅ Live |
| AI agents (spending leak detector, goal tracker) | 📋 Planned |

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
| Kotak Mahindra Bank (savings) | PDF | ✅ |
| State Bank of India (savings) | PDF | ✅ |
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
- Homebrew (macOS)

### One-command setup
```bash
git clone <this-repo-url>
cd finos
bash scripts/dev_setup.sh   # or: make setup
```

This installs Python/Node via mise, creates `.venv`, installs deps, starts Postgres + Redis via Docker, runs migrations, and seeds category rules.

### Running locally
```bash
make dev-api    # FastAPI on http://127.0.0.1:8000  (terminal 1)
make dev-web    # Next.js on  http://127.0.0.1:3000  (terminal 2)
```

On first visit you'll be prompted to set a password for your profile.

### Uploading statements
1. Go to **Accounts** → add your bank accounts and credit cards
2. Go to **Upload** → select the account → upload the statement file
3. Categories are applied automatically on upload

### Connecting live sources
- **Gmail**: Settings → Connections → connect Google, then statement/bill emails are ingested automatically.
- **SMS** (Android app): install the mobile app and grant SMS permission — alerts are parsed and forwarded in real time.
- **Investments**: Settings → Connections → connect Groww / MFCentral / IndMoney.

### Deploying your own instance
`make deploy | deploy-api | deploy-web | deploy-migrate` deploy to a VPS over
SSH, pulling from `origin/main`. Set `VPS`/`VPS_DIR` (see the top of the
`Makefile`) to point at your own server — nothing in this repo is wired to
any specific host.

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

## License

All rights reserved. This repository is shared for reference and portfolio
purposes — please reach out before reusing it in another project.
