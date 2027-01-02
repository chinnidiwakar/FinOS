# Database / Migrations context

## Migration chain
```
0001_core_schema          → all tables + 5 analytical views
0002_person_password      → password_hash on persons
0003_person_role          → role column, first person → admin
0004_sms_columns          → source + txn_ref on transactions
0005_transaction_confidence → confidence + observation_count on transactions
```

## Adding a migration
1. `alembic revision --autogenerate -m "description"` or create manually in `migrations/versions/`
2. Name: `YYYYMMDD_<seq>_<slug>.py`, `revision = "00NN"`, `down_revision = "00(N-1)"`
3. `make migrate` (local) or `make deploy-migrate` (VPS — always after API deploy with schema changes)

## Key transaction columns
| Column | Purpose |
|---|---|
| `source_row_hash` | sha256(account_id\|date\|amount\|description_raw) — statement dedup |
| `source` | "statement" \| "sms" \| "email" |
| `txn_ref` | Normalized UPI/NEFT/IMPS ref — cross-source dedup key |
| `is_pending` | True only while required fields are still missing, such as an unsettled forex alert |
| `confidence` | "provisional" (incomplete) \| "confirmed" (bank SMS, email, or statement) \| "manual" |
| `observation_count` | How many sources have seen this event (SMS=1, SMS+statement=2) |
| `user_category` | Sacred — set by user, never auto-overwrite |
| `txn_time` | Time-of-day, when known — sms/email carry one, statements never do (date-only). Set once at insert via `matcher.Candidate.txn_time`, never overwritten by a later statement merge. Used as a sort tiebreak alongside `txn_date` |
| `notes` | Freeform user-editable note ("why was this payment made") — `PATCH /transactions/{id}/notes` |
| `merchant_clean` | Display merchant; ledger `merchant` filter and search match this field |
| `merchant_match_key` | Lowercase collapsed merchant or description used for exact catalog matching |
| `nature` | "Not my money" classification (`lending`/`reimbursement`/`custody`/`borrowing`/`pass_through`). NULL = ordinary income/expense. Non-null rows are excluded from spend/income AND adjusted out of net worth. Set via `PATCH /transactions/{id}/nature` |
| `counterparty_id` | FK → `counterparties.id` (NULL = unnamed). Names live once in `counterparties`; balances are derived by SUM over that person's transactions — see `api/services/counterparty.py` |

## Transaction catalog / import (migration 0040)
- `user_categories` — person-owned custom category names (`GET/POST/PATCH/DELETE /v1/categories/custom`).
- `category_rules.amount_min` / `amount_max` / `amount_exact` — optional absolute-amount bounds.
- `GET /v1/transactions` also filters by `txn_type`, `amount_min`, `amount_max`, `merchant`, `tag_id`.
- `POST /v1/transactions/bulk`, `/bulk-delete`, `/link-transfer`, `/unlink-transfer`.
- `GET /v1/transactions/{id}/transfer-candidates`.
- `GET/POST/PATCH/DELETE /v1/merchants`.
- `POST /v1/imports/preview|parse|commit` — generic CSV import with review-before-commit.

## Transfer pairing / merchant scope (migration 0041)
- `transactions.transfer_pair_id` — links two existing rows without overwriting `txn_ref`.
- `merchants.person_id` — NULL remains the shared catalog; user-created merchants are private.

## Merchant links (migration 0042)
- `transactions.merchant_id` now uses `ON DELETE SET NULL`, so deleting a catalog merchant keeps the stored merchant text.
- New rows match an exact private name or alias. Historical rows change only after `GET /v1/merchants/{id}/matches` and `POST /v1/merchants/{id}/apply`.

## Merchant match key (migration 0043)
- `transactions.merchant_match_key` stores the lowercase, whitespace-collapsed `merchant_clean` (or `description_raw` when the merchant is blank).
- Historical preview/apply matches this stored key instead of recomputing `regexp_replace` on every row.

## Transfer auto-matching (migration 0044)
- `rejected_transfer_pairs` — ordered `(person_id, txn_a_id, txn_b_id)` PK + `txn_a_id < txn_b_id` check. Dismissed debit↔credit suggestions are skipped until the memory row is removed.
- Suggestions themselves are derived on read (`api/services/transfer_matching.py`) from unpaired transactions ±7 days apart; confirm applies `transfer_pair_id` + a kind (`funds_movement`/`cc_payment`/`investment_contribution`/`loan_payment`).

## Statement Vault + CSV profiles (migration 0045)
- `statement_documents` — private vault row per persisted statement file (`documents_dir/statements/{person_id}/`), SHA-256 unique per person, `status` (`parsed`/`needs_account`/`needs_review`/`unsupported`/`failed`), parser info, inserted/skipped counts, `source` (`upload`/`email`) + `source_ref`. Manual uploads and Gmail statement attachments both persist here; `/v1/statements/vault` lists, downloads, assigns (re-parses) and deletes.
- `csv_import_profiles` — person-owned saved CSV column mappings (`name`, `mapping`, `date_format`, `amount_mode`), unique per person; `/v1/imports/profiles` CRUD.
- AI PDF fallback (`api/services/statement_ai.py`, opt-in `use_ai=true` on upload only): sends extracted statement text to the configured LLM and flags inserted rows `needs_review`; `parsers/pdf_text.py` is the shared PDF→text helper.

## Bill occurrence engine (migration 0046)
- `bills` gains `bill_type` (`bill|subscription|installment|income|transfer`), `snoozed_until`, `installment_no`, `installment_total`; persisted `status` accepts `skipped`, display status adds `snoozed`.
- `rejected_bill_payments` — reject memory for payment candidates (`/v1/bills/{id}/reject-payment`); `reconcile_bills` also learns an adaptive tolerance from paid history.
- `paycheck_schedules` — planned income schedules expanded on the calendar (`/v1/paychecks` CRUD).
- `calendar_feeds` — tokenised ICS feeds (`/v1/calendar/feed` create/rotate/revoke; public `/v1/calendar/bills.ics?token=…`).
- New bill routes: `/v1/bills/calendar?from&to`, `/{id}/payment-candidates`, `/{id}/confirm-payment`, `/{id}/reject-payment`, `/{id}/price-history`.

## Portfolio analytics (migration 0047)
- `portfolio_targets` — per-person allocation targets (`bucket` in equity/debt/gold/crypto/cash/other, `target_pct` summing to 100%), unique per person+bucket.
- `/v1/investments/analytics/*`: `performance` (snapshot-based TWR, volatility/Sharpe/Sortino/max-drawdown, XIRR only for gold lots + NPS reported), `xray` (concentration/currency/asset-class/liquidity/emergency-fund/coverage checks), `allocation` (drift + rebalance plan), `PUT targets`.
- Valuation-first: cost-basis lots/FIFO/realized gains, benchmarks and income-by-security are deferred until trade/lot ingestion exists.

## Retirement Monte Carlo (migration 0048)
- `retirement_plans.return_volatility_pct Numeric(6,3) NOT NULL DEFAULT 12.000` — annual return volatility saved alongside the FIRE plan (`GET/PUT /v1/retirement/plan`).
- `POST /v1/reports/monte-carlo` — stateless seeded simulation (`plan`, `simulations` 100–5000 default 2000, `seed` default 42) using annual log-normal returns; returns success probability, P10–P90 corpus bands by age, probability of reaching the FIRE target, median years corpus lasts and `assumptions_note` (`api/services/monte_carlo.py`). No extra table.

## IDBI SMS + recurring income (migration 0049)
- `recurring_series.direction` — `'expense'` (default, existing rows) or `'income'` (recurring credits). Exposed on `RecurringSeriesRead` (`GET /v1/recurring`).
- `api/services/recurring.py::detect_recurring` now scans both outflows and eligible credits (`txn_type` not in transfer/cc_payment/investment/refund, `nature IS NULL`). Credits are keyed by `income_series_key` (income keyword → merchant → bank+last4 → description fallback) and persisted with `direction='income'`. Income series are **never** materialized as subscription bills (`materialize_recurring_bills` filters `direction == 'expense'`) and are excluded from `/v1/recurring/price-changes`.
- `sms_sender_rules` seeded with `idbibk` / `IDBI Bank` / `bank` for every existing person (matches `DEFAULT_SMS_SENDER_RULES` in `api/repos/sms_sender_rules.py`).
- `parsers/sms_parser.py::_parse_idbi` handles IDBI savings alerts: `NN`-prefixed 5+ digit account masks (trailing 4 used for resolution), `credited|debited for INR …`, channel narration (`Net Banking|UPI|…` → no merchant), `Bal INR …` post-transaction balance, and year-less `as of DD MON HH:MM hrs.` dates inferred from `received_at` (rolling back a year across Dec→Jan). The generic fallback's account-mask regex now accepts any digit run ≥ 4 and takes its trailing 4.

## Counterparty money ("not my money")
- `counterparties` (id, person_id, name, relationship) — one row per friend/sibling/colleague.
- Balance sides: `lending`/`reimbursement` are receivable (`owed_to_you = Σ(-amount)`);
  `custody`/`borrowing`/`pass_through` are payable (`held_by_you = Σ(+amount)`).
- `your_net_worth = gross_net_worth − total_payable + total_receivable` (dashboard +
  net-worth history), so other people's money never inflates your wealth while it sits.
- Analytics must always exclude `Transaction.nature IS NOT NULL` (views updated in 0028).

## Analytical views (read-only, don't modify)
`v_net_worth_daily`, `v_recurring_detected`, `v_monthly_spend`, `v_category_summary`, `v_holdings_summary`
All defined in migration 0001. Query from routes, never modify schema directly.

## person_id is mandatory
Every transaction/holding query must include `.where(Transaction.person_id == person_id)`.
Repos layer (`api/repos/`) is the enforcement point — don't bypass it with raw queries in routes.


## Rules engine v2 (migration 0050)
- `rule_groups` (person-scoped named groups with `position`/`is_active`) and `category_rules` new columns: `group_id`, `position`, `label`, `conditions JSONB` (nested AND/OR condition tree), `actions JSONB` (ordered action list: set_category/set_merchant/set_notes/append_notes/add_tags/remove_tags/set_tags/mark_transfer/split/ai_categorize). Legacy flat columns stay dual-written for old clients.
- `rule_run_logs` stores per-run aggregate rows (`rule_id NULL`) + per-matched-rule rows for `/v1/categories/rules/runs`, `/rules/{id}/runs`, `/rules/health` (never matched / similar / recent errors).
- Rule ordering: group position → rule position → priority → personal over seed. `/rules/preview` simulates the full ordered rule set with action outcomes; `/rules/export` + `/rules/import` (dry-run) carry conditions/actions. Learned rules write structured conditions/actions too. Backup schema bumped to v3.

## Transaction extras (migration 0051)
- `transactions` gains `recurring_series_id` (FK recurring_series ON DELETE SET NULL), `reconciled_at`, `fx_rate`, `fee_amount`, `locked_fields JSONB` (fields edited by hand; `matcher.py` merges never overwrite locked amount/date/description/merchant/txn_type/source).
- New endpoints: `/v1/transactions/name-suggestions`, `POST/DELETE /v1/transactions/{id}/recurring` (manual recurring link, expense/income direction, never duplicates existing series), `PATCH /v1/transactions/{id}/reconciled`, list/export `reconciled` filter; bulk supports `tag_op=replace|add|remove`, explicit null notes/merchant clears and reconciled; CSV export adds Notes/Tags/Nature/FX/Fee/Reconciled; transfer-match confirm accepts `fee_amount` with tolerance; manual create/update accepts FX/fee fields.

## Recurring scheduling v2 (migration 0052)
- `recurring_series` adds `expected_amount`, `second_amount`, `variable_amount`, `source_account_id` (FK holdings SET NULL), `next_expected_source` (`predicted|ack`), `last_ack_payload_key`; detector populates source account + second-most-common amount + variability flag.
- New routes: `GET /v1/recurring/upcoming?days=30` (projected occurrences + income/expense totals), `GET /v1/recurring/calendar?from&to`, `POST /v1/recurring/{id}/ack` (records payload key and optionally shifts next_expected). `GET /v1/bills/anomalies` exposes bill >25% above trailing average.

## Reports v2 (migration 0053)
- `report_presets` (person-scoped saved report view: name, report_type, params JSONB) and `report_monthly_snapshots` (unique person+month cached income/expense/net/savings_rate/net_worth + payload JSONB).
- New routes: `/v1/reports/overview?from&to` (totals + previous period comparison + category deltas + top merchants), `/v1/reports/monthly-comparison?month`, `/v1/reports/monthly-trend?months`, `/v1/reports/presets` CRUD, `/v1/reports/snapshots` (lazily refreshes selected/current month).

## Multi-currency v2 (migration 0054)
- `persons.display_currency` (3-letter code, default INR).
- New `/v1/fx` routes: `GET /fx/rates` (latest per pair), `PUT /fx/rates/{currency}` manual override, `POST /fx/refresh`, `GET /fx/convert?amount&from_currency&to_currency` (cross via INR), `GET/PATCH /fx/preferences`.
