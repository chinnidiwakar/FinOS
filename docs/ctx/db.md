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
| `is_pending` | True for SMS until statement confirms |
| `confidence` | "provisional" (SMS) \| "confirmed" (statement) \| "manual" |
| `observation_count` | How many sources have seen this event (SMS=1, SMS+statement=2) |
| `user_category` | Sacred — set by user, never auto-overwrite |
| `txn_time` | Time-of-day, when known — sms/email carry one, statements never do (date-only). Set once at insert via `matcher.Candidate.txn_time`, never overwritten by a later statement merge. Used as a sort tiebreak alongside `txn_date` |
| `notes` | Freeform user-editable note ("why was this payment made") — `PATCH /transactions/{id}/notes` |

## Analytical views (read-only, don't modify)
`v_net_worth_daily`, `v_recurring_detected`, `v_monthly_spend`, `v_category_summary`, `v_holdings_summary`
All defined in migration 0001. Query from routes, never modify schema directly.

## person_id is mandatory
Every transaction/holding query must include `.where(Transaction.person_id == person_id)`.
Repos layer (`api/repos/`) is the enforcement point — don't bypass it with raw queries in routes.
