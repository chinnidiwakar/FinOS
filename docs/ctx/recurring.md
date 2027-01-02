# Recurring detection context

Detects recurring payments (subscriptions, utility/telecom bills, rent,
insurance, EMIs, **SIP mandates**) and persists them as a confidence-tiered,
reviewable series. Replaced the old stateless recompute-on-read detector that
returned 0 hits on real data.

## Pipeline

```
detect_recurring (recurring.py)          # pure scoring over the person's outflows
        │  RecurringResult[]  (high / medium / uncertain)
        ▼
sync_recurring_series (recurring_sync.py)
        │  upsert into recurring_series   (sticky-aware)
        │  high/medium → active           uncertain → candidate
        ▼
adjudicate_candidates                    # LLM (Haiku/Gemini) on the uncertain ones
        recurring → active   one_off → dismissed   unsure → stays candidate (human review)
```

## Detection (`api/services/recurring.py`)

- **`series_key(description_raw, merchant_clean)`** is the grouping key. It
  prefers the already-resolved `merchant_clean` — critical because email rows
  carry the whole notification body in `description_raw` (date-prefixed), so a
  raw-keyed fallback fragments every row into its own group. Falls back to
  `normalize_merchant`. Returns `(kind, key, label)`; `key` is the canonical
  lowercase grouping key, `label` the display name. Junk (date/greeting) labels
  are rejected.
- **`normalize_merchant`** still returns `(kind, key)` and is shared with the
  `/spend/breakdown?group_by=merchant` endpoint + bills reconciliation. Its
  mandate branch matches `NACH*`, `ECS`, `MANDATE`, and `ACH[-\s]?D[RC]` — incl.
  the SIP form `ACH-DR-<merchant>-<ref>` → merchant token.
- **Mandate inclusion**: `detect_recurring` loads *all* outflows, not just
  spend-category ones, so SIP/insurance mandates (txn_type investment/transfer,
  normally `EXCLUDED_FROM_SPEND`) surface. Non-mandate excluded rows are still
  skipped. **Spend analytics is untouched** — this widening lives only here.
- **`_classify`** tiers: `high` (tight cadence+amount CV, ≥3 obs), `medium`
  (looser / 2-obs), `uncertain` (periodic-ish but fails the gates — the new
  middle ground that used to be dropped). Mandates are always `high`.

## Persistence (`recurring_series`, migration 0015)

Keyed `UNIQUE(person_id, merchant_key)`. Status lifecycle:

| status | meaning | set by |
|---|---|---|
| `active` | detector-confident or LLM/user-confirmed → surfaced + materializable | detection / LLM |
| `candidate` | uncertain, awaiting human review | detection |
| `confirmed` | user said "yes recurring" (sticky) | user verdict |
| `rejected` | user said "not recurring" (sticky) | user verdict |
| `dismissed` | hidden (user, or LLM one-off verdict) (sticky) | user / LLM |

`STICKY_STATUSES` are never overwritten by detection — only the metrics
(amounts, occurrences, last_seen, next_expected) refresh. `LIVE_STATUSES`
(active+confirmed) are what the spend panel + bill materializer read.

## Direction: expense vs income (migration 0049)

`recurring_series.direction` is `'expense'` (default) or `'income'`. Detection
(`detect_recurring`) scans two directions:

- **expense** — outflows (`amount < 0`), keyed by `series_key` (merchant key).
- **income** — eligible credits (`amount > 0`, `txn_type` not in
  transfer/cc_payment/investment/refund, `nature IS NULL`), keyed by
  `income_series_key` (keyword "salary/pension/interest/dividend/rent received"
  → merchant_clean → bank + account last-4 → description fallback).
  A monthly salary credit therefore becomes an active income series
  (`IDBI Bank credit ••6953` or `Salary` when the text names it).

Identity for upsert is `(person_id, direction, merchant_key)` — an expense
"rent" and an income "rent" never collide. Income series are exposed via
`GET /v1/recurring` (`direction: "income"`) for review/tracking but are
**never** materialized as subscription bills and are excluded from
`/v1/recurring/price-changes` and bill amount anomalies.

## LLM adjudication (`recurring_sync.adjudicate_candidates`)

Batches un-adjudicated `candidate` series through `categorization.complete_text`
(Gemini Flash preferred, else Claude Haiku). JSON-array response parsed by
`_parse_adjudication`. No LLM key → no-op (candidates stay in the human queue).

## API / web

- `GET /v1/recurring` → `{active, candidates}`; `POST /v1/recurring/sync`
  (`?use_llm=`); `PATCH /v1/recurring/{id}` `{status}` (confirm/reject/dismiss/active).
- `GET /v1/spend/recurring` (legacy panel) reads LIVE series; lazily runs a
  no-LLM sync if the person has no series yet, so it's never empty on first load.
- `/recurring` web page = review queue + tracked list + Re-detect button.
- Daily `recurring_sync` Cron 02:30 (before `bills_reminders` 03:00).

## Key files

| File | Purpose |
|---|---|
| `api/services/recurring.py` | `series_key`, `normalize_merchant`, `_classify`, `detect_recurring` |
| `api/services/recurring_sync.py` | sync orchestrator + LLM adjudication + Cron job |
| `api/models/recurring.py` | `RecurringSeries` + status constants |
| `api/repos/recurring.py` | person-scoped `upsert_series` (sticky-aware) / `list_series` / `set_status` |
| `api/routes/v1/recurring.py` | routes |
| `web/app/recurring/` | page + review-queue client |
| `tests/api/test_recurring.py`, `test_recurring_series.py` | unit + service tests |

## Gotchas

- Don't add `investment`/`transfer` to spend analytics — the recurring widening
  is detector-local. CLAUDE.md Never-break #1 still holds.
- Multiple SIP funds under one broker (e.g. several `ACH-DR-Groww-*`) collapse
  into a single "Groww" series; `median_gap` can be 0 (same-day debits) → no
  `next_expected` → not materialized as a bill (intentional, avoids spam).
