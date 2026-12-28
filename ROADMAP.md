# FinOS Roadmap

Living tracker. Update this file whenever a task is completed or added.
Last updated: 2026-12-28

> **Client note (Dec 2026):** The active clients are **FinSureUI** (React + Vite + Tailwind) and **FinSureMobile** (native Android, Kotlin + Jetpack Compose). The legacy `FinOS/web/` (Next.js) and `FinOS/android-app/` (KMP) trees were retired and removed on 2026-12-28.

---

## December 2026 — recent shipped work

- **Forex transactions** — typed `fx_currency` / `fx_amount` / `fx_inr_amount` fields with statement settlement (migration `0034`), UI `TxnAmount` and mobile parity.
- **Insurance** — LIC and HDFC ERGO PDF parsers, policy/document verification endpoints, premium reconciliation, dashboard and policy detail screens in both clients.
- **Investment connectors** — Groww, MFCentral and Zerodha Kite (OAuth + `finsure://connections` mobile deep-link callback); Google/Gmail per-profile OAuth connections.
- **Budgets, goals, tags, splits & attachments** — migrations `0035`/`0036` with API routes; budgets/goals widgets, transaction splits, tags, attachments, Sankey cashflow and account sparklines in the clients.
- **Security & admin** — TOTP MFA, invite codes + signup kill-switch, full ZIP backup export/idempotent import, duplicate-merge review queue, category-rule dry-run preview, loans/EMI, retirement planner, Web Push.
- **SMS & email ingestion hardening** — ICICI/YES BANK/OneCard/Axis SMS parsers, default SMS sender-rule self-healing, JobScheduler retry queue + SMS Activity Log, Gmail 404/transient-DNS handling, IDBI statement + blank-error fixes.
- **FinSureMobile** — native Compose tablet/foldable UI (adaptive rail, master-detail, two-column layouts, adaptive dialogs, hinge spacing), Glass HUD navigation, fail-safe privacy blur, smooth trend-colored net-worth sparkline; Play closed-testing tablet availability fixed (`telephony`/`fingerprint` declared `required=false`, versionCode 6).
- **FinSureUI** — responsive/adaptive tablet/foldable layout branch (`feat/adaptive-web-ui`) pending real-data evaluation before merge.
- **Legacy cleanup** — retired `FinOS/web/` and `FinOS/android-app/` along with their CI, compose, Dockerfile, nginx, Makefile, and dev-setup references.

---

## Phase v1 — Spend Visibility

### Infrastructure ✅
- [x] Project scaffold (Docker Compose, mise, SOPS, Makefile)
- [x] Dev setup script (`make setup`, Colima support)
- [x] Postgres 16 + core schema migrations (9 tables, 5 analytical views)
- [x] FastAPI skeleton + APScheduler + Redis ingestion queue
- [x] Web client — **FinSureUI** (React + Vite + Tailwind + Recharts, separate repo); legacy Next.js `FinOS/web/` removed 2026-12-28
- [x] Native Android client — **FinSureMobile** (Kotlin, Jetpack Compose, Hilt, Retrofit)
- [x] Local venv + TypeScript type checking in CI

### Parsers ✅ / ❌
- [x] Axis savings — PDF + CSV
- [x] HDFC savings — TXT
- [x] Axis CC × 3 cards — XLSX (password: filename)
- [x] HDFC CC — CSV (`~|~` format)
- [ ] Kotak savings — need statement file
- [ ] ICICI Amazon Pay CC — need statement file
- [ ] Scapia CC — need statement file
- [ ] PPF / FD — manual entry form (web UI)
- [ ] Cash / side income / gifts — manual entry form

### Ingestion ✅
- [x] Upload via web UI (parse → dedup → `source_row_hash`)
- [x] Parser auto-dispatches by file type + content
- [x] Statement balance → `holding_valuations` on upload
- [x] Ingestion queue (Redis → DB, polls every 30s)
- [x] SMS real-time ingest (Android → POST /v1/ingest/sms, Tier-0/Tier-1 cross-source dedup)
- [x] Per-user SMS ingest token (`persons.sms_ingest_token`, migration 0012): `X-API-Key` maps each SMS to its owner + scopes account resolution; global key kept as legacy fallback; managed in Settings → SMS Webhook
- [x] Android app login screen (`POST /v1/auth/login` → fetches and stores the per-user SMS token; old hardcoded build-time key removed) + bottom-nav tabs (Web App WebView w/ cookie SSO, SMS Monitor, Info Tracker, Settings/Log out)
- [x] Gmail email ingest (APScheduler 5 min, HDFC CC UPI + Axis CC/savings/NEFT, `email_messages` idempotency table, Tier-1 extended to email source)
- [x] Per-profile connections (Connections page, OAuth connectors): each profile connects its own Google account, encrypted tokens, auto-sync toggle, generic provider registry (migration 0008)
- [x] Connect Gmail via Connections page on VPS (register Web OAuth client + redirect URIs, set `GOOGLE_OAUTH_*` / `PUBLIC_BASE_URL`; per-profile OAuth connections with encrypted tokens)
- [x] Statement PDF email attachments (per-message attachment ingest with password candidate retries, per-holding overrides)
- [x] Utility bill notification emails (electricity, gas via Amazon Pay/Bharat Connect; Wi-Fi + mobile via Airtel) → `kind="utility"` bills, auto-settled from Amazon Pay's own payment-confirmation email (`parsers/bill_email_parser.py`, `docs/ctx/bills.md`)
- [x] `/bills` page: a top-level "Due" section (any open bill, any category) separate from per-category history sections (Credit Cards/Electricity/Gas/Internet/Mobile/Subscriptions) + settlement-provenance label (`paid_via`) — `bills.category` migration `0025`; Paid/Dismiss actions only ever show on still-open bills

### Categorization ✅
- [x] Rule engine (regex/contains/exact, priority-ordered)
- [x] 141 seed rules (food, investments, dividends, transfers, salary...)
- [x] Gemini Flash LLM batch (manual trigger from Categories page)
- [x] `txn_type` auto-sync (Transfer / CC Payment excluded from analytics)
- [x] Inline manual category edit from Transactions page
- [ ] pgvector semantic similarity tier (before LLM, cost-saving)
- [x] LLM auto-loop (multi-pass until 0 uncategorized)
- [x] Nightly auto-categorization scheduler — 2am job now loops LLM batches until 0 uncategorized (bounded, 2026-07-08)

### Web UI ✅
- [x] Dashboard — monthly spend chart, account balances, recent transactions
- [x] Spend Analysis — category breakdown, drill-down, needs-review, bulk confirm
- [x] Transactions — paginated, account filter chips, time period filters
- [x] Accounts — balance, account number, IFSC, CC utilization bar, edit
- [x] Categories — CRUD rules, apply rules, apply + LLM
- [x] Upload — grouped account dropdown, format guide
- [x] Investments — Stocks / ETFs / Mutual Funds / US Stocks sub-views

### Still needed for v1 ❌
- [ ] **Sheets sync** — nightly push of 5 views to Google Sheets via service account
- [x] Net worth trend chart (area chart on Investments Overview)
- [x] Recurring transactions detection UI (v_recurring_detected, on Spend page)
- [x] Transaction search bar
- [ ] Salary / Form 16 parser
- [x] Export transactions as CSV from web

---

## Phase v2 — Net Worth & Investments

### MCP Integrations ✅ / ❌
- [x] Groww MCP → equity stocks (34) + ETFs (2)
- [x] IndMoney MCP → mutual funds (12 funds, Equity/Liquid/Gold)
- [x] IndMoney MCP → US stocks (NVDA, TSLA, AAPL, AMZN, META)
- [ ] Groww MCP → mutual funds (Groww MCP doesn't support; use MFCentral partner sync / IndMoney)
- [x] IndMoney MCP → NPS (₹2.03L, +33.5%). EPF empty in account.
- [x] Automated daily sync (IndMoney MCP OAuth job; Groww via connector sync; MFCentral CAS connector)

### Holdings & Valuations ❌
- [x] Net worth trend page (area chart on Investments page)
- [x] Savings rate trend — Dashboard is now a cash-flow view: monthly Income vs Spend bars + "In ₹X · saved ₹Y" on the This Month card (2026-07-08)
- [ ] Allocation drift alerts (e.g. equity >70% → notify)
- [ ] PPF / NPS manual valuation entry (add to Accounts, update quarterly)
- [ ] FD maturity tracker

---

## Phase v3 — FinOS Agents (not started)

- [ ] Read-only SQL agent (natural language → SQL → result)
- [ ] Spending leak detector (recurring charges you forgot about)
- [x] Goal tracker (goals + account pledges, budgets, recurring price-change alerts)
- [ ] Financial advisor (monthly summary, insights, suggestions) — retirement projection, loans/EMI summary and insights feed exist; advisor narrative remains

### MCP server (plan: `docs/plans/mcp-server.md`) — Phase 0 ✅ / Phase 1 ✅
- [x] Phase 0 — local stdio MCP server (2026-07-11): per-person `mcp_token`
      auth, 8 read-only tools (dashboard/portfolio/transactions/spend/bills/
      recurring/reconciliation), audit-logged via `audit_events`. See
      `docs/ctx/mcp.md`.
- [x] Phase 1 — remote OAuth connector for claude.ai (2026-07-24): FinOS is
      now an OAuth 2.1 authorization server (dynamic client registration +
      PKCE) via a new `mcp-oauth` sidecar container, reusing Phase 0's tools
      and `mcp_token` bridge under the hood. Settings → Connected Apps for
      revocation. See `docs/ctx/mcp.md`. Not yet deployed to prod — see
      CLAUDE.md's changelog entry for what's still needed before `deploy-mcp-oauth`.

---

## Phase v4 — Mobile: Kotlin Multiplatform (Android + iOS) — **legacy, superseded**

> **Superseded (Dec 2026):** The active mobile client is **FinSureMobile** (`FinSureMobile/`, native Android Jetpack Compose). The legacy `FinOS/android-app/` KMP tree below was removed from the repo on 2026-12-28 (along with `FinOS/web/`) — this section is kept for history only.

Replaces `android-app/FinanceTracker/`'s WebView-embedded dashboard with a native
Compose Multiplatform app shared across Android and iOS. Incremental rollout —
`FinanceTracker/` keeps shipping unchanged until `finos-kmp` reaches parity.

### Phase 0 — Toolchain scaffold ✅
- [x] New `android-app/finos-kmp/` KMP project (`shared` + `androidApp` + `iosApp`), `FinanceTracker/` untouched
- [x] `shared` module: Kotlin 2.0.21, Compose Multiplatform 1.7.1, targets `androidTarget` + `iosX64`/`iosArm64`/`iosSimulatorArm64`
- [x] `androidApp`: placeholder Compose screen, builds real APK (`./gradlew :androidApp:assembleDebug` verified locally)
- [x] `iosApp`: XcodeGen `project.yml` + SwiftUI entry point embedding `ComposeUIViewController` (spec validated via `xcodegen generate`; **not build-verified** — this Mac only has Xcode Command Line Tools, not full Xcode)
- [x] `android-build` CI job added (GitHub Actions, path-filtered to `android-app/finos-kmp/**`)
- [ ] `ios-build` CI job — needs a macOS runner (paid GitHub Actions minutes); deliberately not added yet, needs a go-ahead given the cost
- [ ] Verify `androidApp` actually launches on a device/emulator (build succeeded but no device was connected to test on)
- [ ] Verify `iosApp` builds/runs in Simulator on a Mac with full Xcode installed

### Phase 1 — Shared networking/auth/models (not started)
- [ ] Ktor Client + kotlinx.serialization in `commonMain`, replacing `FinanceTracker`'s raw OkHttp/`org.json`
- [ ] Koin DI, replacing Hilt (no Hilt-KMP)
- [ ] `TokenStore` behind multiplatform-settings (EncryptedSharedPreferences on Android, Keychain on iOS)
- [ ] Fix `TokenStore.isLoggedIn()` to check session-cookie presence, not SMS-token presence (latent bug in current app)
- [ ] Real shared Login screen, proven against the production API on both platforms

### Phase 2 — Pilot native screen (not started)
- [ ] Dashboard (`GET /v1/dashboard/summary`) — first fully shared screen, template for every later port

### Phase 3+ — Replace WebView screen-by-screen (not started)
Priority: Transactions → Net Worth → Accounts → Spend → Investments (per sub-route) → Bills → Recurring → Categories → Connections → Settings → Activity → Upload.

### Open questions (deferred, not blocking)
- [ ] Info Tracker feature (`InfoTrackerScreen`/`InfoItem`/`InfoCategory`) — drop, keep Android-only, or port to iOS too?
- [ ] iOS distribution: TestFlight-only (personal use) vs. public App Store listing?

---

## Phase M — Public landing page + live demo ✅ (2026-07-08)

- [x] Marketing landing page at `/` (dashboard moved to `/dashboard`) — hero, feature grid, differentiators, roadmap summary, live-demo section
- [x] Nightly-reset public demo account (`api/services/demo_reset.py`, `persons.is_demo`) seeded with fake data across all holding types, transactions, bills, recurring series
- [ ] Custom OG/social preview image for the landing page
- [x] Site-wide page-view analytics (Google Analytics 4, 2026-08-14) — every route, incl. logged-in pages
- [ ] Analytics on landing-page CTA clicks specifically (GA4 is in place now, this is just adding `gtag('event', ...)` calls to the CTA buttons)

---

## Phase U — UI/UX + auto-learning (plan: `docs/plans/auto-learning-and-visibility.md`)

Full gap catalog and phasing live in the plan doc — read it before picking up an item here.

### Shipped 2026-07-08 (first slice)
- [x] Sidebar IA regrouped: Dashboard / Money / Plan / Wealth / System; investments `?tab=` entries removed from nav
- [x] Mobile bottom tab bar (Home/Txns/Spend/Bills/Wealth) — hamburger keeps the long tail
- [x] PWA: manifest + generated app icons + middleware public-asset bypass (installable on Android/iOS)
- [x] Root `loading.tsx` skeleton + `error.tsx` boundary (was: silent nav, hard-crash on fetch failure)
- [x] Dashboard cash-flow (B1): income per month in summary API, dual-bar chart, net-saved line
- [x] Gemini model-cache reset bug (`global` missing) + nightly LLM loop to 0 uncategorized (A4)
- [x] `resolve_account` refuses ambiguous last4 matches instead of guessing (C1)

### Next (from the plan, in leverage order)
- [ ] B2 freshness badges (per-account "as of", net-worth "excludes N unvalued holdings")
- [ ] B3 needs-attention rollup (`GET /v1/attention`: uncategorized, aging pending SMS, suspicious transfers nightly, parser gaps)
- [ ] A1 person-scoped `category_rules` → A2 learn rules from user corrections → A3 pgvector tier
- [ ] B4 notification digest (ntfy/Telegram)
- [ ] C2 valuation-staleness job · C3 CAMS daily MF loop · C4 Scapia password / Form 16
- [x] U-B (partial): category color map — shared `docs/design/category-colors.json` token, retires the drifting `CAT_COLORS`/`CAT_HEX` web duplicates + adds the mapping to mobile for the first time (2026-08-12, see `docs/plans/design-system.md`)
- [x] U-B (partial): manual transaction entry (add/edit/delete on web and mobile)
- [ ] U-B (remaining): Cmd+K palette, bulk actions

### Shared design system (plan: `docs/plans/design-system.md`) ✅ v1 shipped 2026-08-12
- [x] Token spec (`docs/design/tokens.md`) — spacing/elevation/motion/typography scales + category-color map, shared by web `tailwind.config.ts` and mobile `ui/theme/*.kt`
- [x] Web: 11 missing shadcn/Radix primitives (Tooltip, Tabs, Table, Switch, Checkbox, Radio Group, Popover, Avatar, Progress, Dropdown Menu, Toast/sonner)
- [x] Mobile: `FinBottomSheet`, `FinTabs`, multi-select `PillFilterRow` overload
- [x] Finance-specific components on both platforms: category chip, stat/KPI tile, connection-card header/status badge, empty state; web-only filter bar (mobile already had `PillFilterRow`)
- [x] Retrofitted into real screens as proof points: web `spend-client.tsx` + `connections/*`, mobile `DashboardScreen.kt` + `TransactionsScreen.kt`
- [x] Dev-only component showcases for eyeballing in light/dark: web `/design` route, mobile `Screen.Design` (both deliberately unlinked from nav)
- [x] Found + fixed a real pre-existing bug while building this: mobile's `finosTypography()` only set 10 of Material3's 15 typography slots, and the unset default button/tab text-style slot (`labelLarge`) had been repurposed as a 24sp-bold "KPI" style nothing actually referenced — every default-styled Button/OutlinedButton/TextButton/Tab in the app was rendering oversized bold labels instead of a normal button size

---

## Bugs & Polish

- [x] Gemini model fallback: auto-detects from candidate list, caches result — add fallback model detection
- [x] LLM batch size is 80 — nightly auto-categorization now loops bounded batches until 0 uncategorized
- [ ] HDFC PDF is password-protected + broken text rendering — TXT-only for now; revisit
- [ ] Axis CC PDF password format (filename as password) — document clearly
- [ ] `portfolio_xirr` from Groww is null — not shown anywhere yet
- [ ] 4 unknown/delisted holdings in Groww portfolio (bonus shares) — shown separately, no action needed

---

## Data Sources Status

| Source | Frequency | Method | Status |
|---|---|---|---|
| Axis savings (salary) | Monthly | PDF + CSV + relationship-statement email (auto) | ✅ |
| HDFC savings | Monthly | TXT + combined-statement email (auto) | ✅ |
| Axis CC × 3 | Monthly | XLSX | ✅ |
| HDFC CC (Tata Infinity) | Monthly | CSV | ✅ |
| Kotak savings | Monthly | PDF/CSV | ❌ need file |
| ICICI Amazon Pay CC | Monthly | PDF | ❌ need file |
| Scapia CC | Monthly | PDF | ❌ need file |
| Electricity + gas bills | Monthly | Amazon Pay email (auto) | ✅ |
| Airtel Wi-Fi + mobile bills | Monthly | Airtel email (auto) | ✅ |
| Groww stocks + ETFs | Daily | MCP (manual) | ✅ |
| IndMoney mutual funds | Daily | MCP (manual) | ✅ |
| IndMoney US stocks | Daily | MCP (manual) | ✅ |
| PPF | Quarterly | Manual | ❌ |
| FDs | Quarterly | Manual | ❌ |
| NPS / EPF | Quarterly | IndMoney MCP | ❌ |
| Salary / Form 16 | Annual | Upload + parse | ❌ |
