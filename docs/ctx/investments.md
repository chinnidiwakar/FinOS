# Investments / MCP sync context

## Page scope — Accounts vs Investments vs Net Worth

Three different pages slice the same `holdings` table three different ways. This is the durable definition — read it before adding a new `holding_type` or changing `ACCOUNT_TYPES`/`INVESTMENT_TYPES` (`api/repos/holdings.py`):

- **Accounts** (`/accounts`): transactional/operational holdings with day-to-day CRUD — `savings_account`, `current_account`, `credit_card`, `fd`, `other` (`ACCOUNT_TYPES`). This is where you add/edit/delete any of these.
- **Investments** (`/investments`): growth-oriented holdings tracked for balance/returns — `stock`, `mutual_fund`, `etf`, `us_stock`, `ppf`, `nps`, `gold`, `epf`, and `fd` (`INVESTMENT_TYPES`). **`fd` is the one deliberately dual-classified type** — it lives in both sets: its CRUD/UI home stays on `/accounts` (it's a bank product, often the same bank as your savings account), but its current value also rolls into this page's totals and "Balance Only" tile group (alongside PPF/NPS/Gold, since it has no cost basis either). This was a conscious choice after a user found FD invisible here despite being economically an investment — see the 2026-06-20 CLAUDE.md changelog entry for the full reasoning.
- **Net Worth** (`/net-worth`): the canonical full picture. Every active holding, partitioned into four **non-overlapping** buckets that sum exactly to net worth: Bank Accounts, Fixed Deposits, Investments (the *pure* non-FD investment types — `dashboard.py`'s `total_investments`, which naturally excludes `fd` since it's still in `ACCOUNT_TYPES`), Credit Cards (the one liability type). FD gets its own bucket here rather than being folded into "Investments," so the same money never appears twice on one screen. `GET /v1/investments/net-worth-history` backs the trend chart here — it has no type filter at all, so it doesn't need to know about this bucketing.

## Manual sync workflow
1. Call MCP tool to fetch portfolio data
2. POST result to sync endpoint
3. Sync script transforms and upserts into `holdings` table

## Sync endpoints + MCP tools
| Source | MCP tool | Endpoint |
|---|---|---|
| Groww stocks + ETFs | `mcp__claude_ai_Groww__get_equity_portfolio_holdings` | `POST /v1/sync/groww` |
| IndMoney mutual funds | `mcp__claude_ai_IndMoney__networth_holdings(asset_type="MF")` | `POST /v1/sync/indmoney-mf` |
| IndMoney US stocks | `mcp__claude_ai_IndMoney__networth_holdings(asset_type="US_STOCK")` | `POST /v1/sync/indmoney-us` |
| IndMoney NPS | `mcp__claude_ai_IndMoney__networth_holdings(asset_type="NPS")` | `POST /v1/sync/indmoney-nps` |
| IndMoney PPF | `mcp__claude_ai_IndMoney__networth_holdings(asset_type="PPF")` | `POST /v1/sync/indmoney-ppf` |
| CAMS / KFintech CAS PDF | `parsers/cams_cas_pdf.py` | `POST /v1/sync/cams-cas` (multipart, password form field) |

PPF and NPS return the same flat single-row shape as MF/US stocks
(`investment_code, investment, invested_amount, market_value, total_pnl, pnl_per,
total_units, unit_price, broker, assetclass_l2` — units/unit_price are always 0,
there's no per-instrument detail), so they reuse the generic `_sync_indmoney`
transformer in `sync/indmoney_sync.py`.

**PPF has a second, fully self-service sync path that doesn't depend on Claude
at all**: upload an HDFC PPF statement PDF directly (`/upload` → "PPF Statement"
mode → `POST /v1/sync/ppf-statement`, see `parsers/hdfc_ppf_pdf.py` +
`sync/ppf_statement_sync.py`, `docs/ctx/parsers.md` for the parsing detail).
**Known dedup gap**: the IndMoney path matches an existing `ppf` holding by
`metadata.investment_code`; the PDF-statement path matches by
`metadata.account_number`. If a holding only has one of those two keys set and
you later sync it via the *other* path, today's code creates a second `ppf`
holding instead of updating the first — not fixed here since a smarter fallback
(e.g. "merge if there's exactly one ppf holding") risks wrongly merging two
genuinely different PPF accounts. Not currently hit on the real account (its
one `ppf` holding already carries `account_number`, set manually via the
`/investments/ppf` Add form), but watch for it if IndMoney PPF sync is ever
run on a holding that lacks an `account_number`.

**Gold has no IndMoney/Groww source.** IndMoney's `networth_holdings` /
`networth_allocation_breakdown` `asset_type` enum has no `GOLD` value — gold only
appears as an `assetclass_l2: "Gold"` aggregate nested inside the MF breakdown
(i.e. gold mutual funds/ETFs, which already sync as ordinary `mutual_fund`
holdings tagged `subtype: "Gold"`). Physical gold / SGBs held outside a fund have
no MCP source — but unlike PPF/NPS, gold *is* fully automated via a different
route: a real backend Cron job hitting public, key-less price APIs (see below).
This works precisely because gold's price is public market data, not something
that lives inside your IndMoney/Groww account.

## Gold auto-pricing (`api/services/gold_price.py`)
`fetch_india_24k_price_per_gram(city="Mumbai")` → `GET
https://resources.groww.in/web-assets/json/growth/gold-rates.json` → `{rates:
[{city, todayPrice, yesterdayPrice}, ...]}`, a real published India retail
24K rate (INR/gram) by city, no signup/key. Mumbai is the default (India's
bullion trade hub, the conventional "national" reference city — most cities
in the feed cluster within ~1.7% of it anyway); falls back to the feed's
first entry (with a warning log) if the requested city isn't present.
`price_per_gram = price_24k × PURITY_FACTORS[purity]`,
`PURITY_FACTORS = {"24K": 1.0, "22K": 0.916, "18K": 0.75}` (unset/"Other" →
24K) since Indian jewellery is usually 22K, not pure 24K.

**History — two iterations before landing here, all in one session
(2026-06-19), driven by user-reported real-world comparisons:**
1. **v1**: chained two international APIs — `api.gold-api.com/price/XAU`
   (spot, USD/oz) × `open.er-api.com/v6/latest/USD` (USD→INR) — into a raw
   spot-converted INR/gram price. User compared against their digital-gold
   app (Gullak): ours computed ₹12,599.76/g (24K) vs Gullak's ₹14,962.19/g —
   **18.75% too low**.
2. **v2**: traced the gap to gold imports into India carrying customs duty +
   GST on top of international spot — added `INDIA_TAX_FACTOR = 1.15 (10%
   basic customs duty + 5% AIDC, hiked from 6% total in May 2026) × 1.03
   (GST) = 1.1845`, which alone explained 18.45 of the 18.75 points (residual
   <1% — platform margin/timing noise). User asked "can we use Google API?"
   — no: there's no key-less REST Google API for commodity prices,
   `GOOGLEFINANCE` is Sheets-only and doesn't expose `XAUINR`, and it
   wouldn't have modeled Indian duty/GST anyway (just another spot feed).
3. **v3 (current)**: user found
   `resources.groww.in/web-assets/json/growth/gold-rates.json` — a real
   India-market rate, no synthetic tax modeling needed at all. Replaced the
   two-API spot+tax-stack approach entirely; one fetch instead of two, no
   guessed constants, and it lands within ~0.2–0.4% of the Gullak comparison
   that exposed the original bug (vs the always-present residual any
   synthetic tax stack would carry). Still not a jeweller's exact buy-back
   quote (making charges/dealer margin still unmodeled).

**Caveat**: this is an undocumented internal Groww web asset, not a real API
product — no contract, no versioning, could change shape or disappear without
notice. If gold auto-pricing starts failing, check this URL first.

Two ways it reaches a `gold` holding's `metadata.quantity_grams × price`, both via
`upsert_holding_valuation(..., source="gold_price_api")`:
- **Daily Cron**: `run_gold_price_job()`, registered in `api/main.py` at 02:45
  (between `recurring_sync` 02:30 and `bills_reminders` 03:00) — fetches the two
  rates *once* per run, then prices every active `gold` holding with
  `quantity_grams` set, across all persons. Per-holding failures are caught/logged,
  never crash the run; if the upstream fetch itself fails the whole run skips
  cleanly (retries next day, or via the on-demand button below).
- **On-demand**: `POST /v1/holdings/{id}/valuations/auto` — 400s if the holding
  isn't `gold` or has no `quantity_grams`; 502 if either upstream API is down.
  The web "Update Balance" dialog shows a "Use today's gold price" button when
  applicable (`canAutoPrice` in `update-balance-dialog.tsx`).

A manual override (`POST /v1/holdings/{id}/valuations`, `source="manual"`) is
always still available right next to it — for a real appraisal/buy-back quote, or
gold without a weight on file. Whichever ran later for a given date wins (last-write-wins
on `(holding_id, as_of_date)`, same as every other valuation source).

## Manual add / update / delete
- `POST /v1/holdings` — create (any `holding_type`, free-form `metadata`)
- `PATCH /v1/holdings/{id}` — rename, change institution/metadata, deactivate
- `POST /v1/holdings/{id}/valuations` — record a manual balance (`{value, as_of_date?}`,
  `source="manual"`) for holdings with no statement/SMS/email/MCP feed — this is how
  a manually-added PPF/NPS/gold holding's balance gets updated over time
- `POST /v1/holdings/{id}/valuations/auto` — gold-only, see above
- `DELETE /v1/holdings/{id}` — hard-deletes the holding + its valuations/flows;
  refuses (409) if bank-statement transactions reference it via `account_id` —
  deactivate (`is_active=false`) those instead

**PPF/NPS/Gold have their own dedicated pages** — `/investments/ppf`,
`/investments/nps`, `/investments/gold` (`web/app/investments/{ppf,nps,gold}/page.tsx`,
all thin wrappers around the shared `web/app/investments/investment-type-section.tsx`).
They were originally on `/accounts` alongside bank accounts/CC/FD/other, but moved
out entirely (not duplicated) after user feedback that managing investments from an
"Accounts" page was confusing — one home per type now. Each page lists holdings of
that type (filtered from `GET /v1/holdings`, no backend query-param needed) with
**always-visible** (not hover-gated, unlike `/accounts`) Update Balance/Edit/Delete
actions, plus an "Add {Type}" button. `/accounts` keeps savings/current/CC/FD/other.

The generic CRUD dialogs (`HoldingForm`, `AddHoldingDialog`, `EditHoldingDialog`,
`UpdateBalanceDialog`, `DeleteHoldingButton`) live in `web/components/holdings/` —
moved there from `web/app/accounts/` since they're now shared across two route
trees, matching this repo's convention of shared UI in `components/` vs
route-specific UI in `app/<route>/`. `HoldingForm` gained a `lockedType` prop
(hides the Type `<Select>` entirely, forces that type) so the dedicated pages'
"Add" button can't create the wrong type; `AddHoldingDialog` threads it through
plus an optional `title`. The `/accounts` "Add Account" dropdown (`HOLDING_TYPES`
in `holding-form.tsx`) excludes `ppf`/`nps`/`gold` (dedicated pages only) *and*
`stock`/`mutual_fund`/`us_stock` (sync-only, matched by `metadata.isin`/
`investment_code` — a manually-created one would never reconcile with sync and
would show as a broken zero-quantity row). Fields are still grouped per type
internally regardless of entry point (bank accounts get account-number+IFSC;
PPF/NPS get an optional account/PRAN number, no IFSC; gold gets
quantity/purity/form, no institution).

`MANUALLY_VALUED_TYPES` (`web/lib/holding-types.ts` — kept out of the `"use
client"` form file so server components can import it as a plain `Set`, not an
opaque RSC client reference) still includes `ppf`/`nps`/`gold`/`fd`/`other` and
gates the "Update Balance" wallet-icon button on both `/accounts` and the
dedicated pages — unrelated to *which page* a type lives on.

## P&L / Returns require a recorded cost basis
`get_portfolio()` (`api/routes/v1/investments.py`) computes `has_cost_basis =
"invested_value" in m or "invested_amount" in m` **per holding** — these keys are
absent (not zero) on manually-added PPF/Gold, which have no buy price to compare
against. When absent, `pnl`/`pnl_pct` are `None`, never `0` — a `None` means "no
return to show," a `0` would mean "broke even," and conflating the two (the old
bug) made a Gold holding's full balance look like 100% profit at 0.00% return.

`TypeSummary` carries a `tracks_returns: bool` (true if *any* holding of that type
has a cost basis) plus nullable `pnl`/`pnl_pct`. `total_pnl`/`total_pnl_pct` and each
type bucket's `pnl`/`pnl_pct` are derived only from cost-basis-tracked holdings'
current value — but `total_current`/bucket `current` still include the *full*
balance of every holding, tracked or not, since a PPF/Gold balance is still real
net worth, just not measurable "profit." The web Overview page
(`web/app/investments/page.tsx`) renders type-summary tiles in two segregated
groups, "Tracked Returns" vs "Balance Only — no cost basis on file" (the latter
shows current value with no P&L line), and the top 4 summary tiles caption
Total P&L/Returns as "Tracked investments only" since they no longer cover every
rupee in "Current Value." Fixed 2026-06-19 after a user screenshot question ("Is
this networth correct?") surfaced the contradictory card.

## Holdings model
`holding_type`: `"stock"` | `"etf"` | `"mutual_fund"` | `"us_stock"` | `"nps"` | `"ppf"` | `"gold"` | `"credit_card"` | `"savings_account"`
`metadata_`: JSONB — flexible per type. Stocks: `{isin, trading_symbol, quantity, average_price, pnl, ...}`. CC: `{last4}`. Savings: `{account_number, ifsc_code}`. Gold: `{quantity_grams, purity, form}`.
`ACCOUNT_TYPES` (→ `/accounts`, `accounts_only=true`) = `savings_account, current_account, credit_card, fd, other` — PPF/NPS/Gold are **not** in it.
`INVESTMENT_TYPES` (→ `/investments` totals + net-worth history) = `stock, etf, mutual_fund, us_stock, nps, epf, gold, ppf` — all three now included (PPF wasn't before this page split).
A type can be in neither/either/both sets independently — they're just two membership checks, not a partition.

## Remaining work
- EPF balance not available via IndMoney MCP (tool returns empty)
- PPF/NPS automated daily sync not wired up — MCP tools only run inside a Claude
  conversation, so "automated" for these two means conversational (ask Claude to
  "sync my PPF/NPS"), not a background Cron job.
- **US stocks are now the second exception** (2026-08-06, `docs/ctx/connections.md`
  → IndMoney): a real Cron job, but not via MCP-inside-a-conversation like gold's
  public-API job — instead a per-profile OAuth **Connection** to IndMoney's own
  remote MCP server (`https://mcp.indmoney.com/mcp`), authenticated directly by
  the backend job (no Claude/LLM in the loop) and calling the same
  `networth_holdings(asset_type="US_STOCK")` tool the manual workflow uses. See
  `docs/ctx/connections.md` for the OAuth/PKCE/dynamic-registration detail.
  PPF/NPS/MF could reuse this same connection later — not built yet.
- 4 unknown/delisted holdings in Groww (bonus shares) — shown as Unknown, no action needed
