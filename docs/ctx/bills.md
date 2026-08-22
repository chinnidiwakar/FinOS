# Bills / Reminders context

The reminder engine surfaces upcoming/overdue payment obligations (CC statements,
utility bills, predicted subscriptions). In-app only — no push/email channel.

## Core invariant

`bills.status` stores only the persisted state: `open | paid | dismissed`.
The display states `overdue` / `due_soon` / `upcoming` are **derived from
`due_date` vs. today on every read** (`api/services/bills.py::display_status`),
never stored. So there is no nightly status-mutation job.

`due_soon` = within `DUE_SOON_DAYS` (5). Recurring predictions look `LOOKAHEAD_DAYS`
(14) ahead.

## `category` (migration `0025`) — finer-grained than `kind`

`kind` (`cc_statement | utility | subscription`) can't distinguish electricity
from gas from Wi-Fi from mobile — all four share `kind="utility"`. `category`
(`credit_card | electricity | gas | wifi | mobile | subscription | None`) is
what the `/bills` page actually groups by. Every creation call site passes it
explicitly (the bill-email parser already knows the real category —
`BillNotice.category` — same for the CC-statement path (`"credit_card"`) and
recurring materializer (`"subscription"`)); a manual bill lets the user pick
one from the same set via a dropdown. `None` means an older row (predates this
column) or a source that doesn't know its category — the frontend's
`categoryOf()` (`web/lib/bill-categories.ts`) falls back to `kind` in that
case, so nothing silently vanishes off the page. Migration `0025` backfills
existing rows via `kind` + a biller-name keyword match (best-effort, not a
source of truth going forward).

## `paid_via` — settlement provenance (not persisted directly)

Derived in `api/routes/v1/bills.py::_paid_via`, not stored as its own column
— reuses the existing `paid_txn_id`/`source_ref` fields:
- `paid_txn_id` set → `"bank_transaction"` (matched by the `reconcile_bills`
  merchant/amount sweep).
- `paid_txn_id` null but `source_ref` starts with `"amazonpay"` →
  `"amazon_pay"` (settled directly from Amazon Pay's own confirmation via
  `settle_bill_by_account`, which overwrites `source_ref` with
  `f"amazonpay:{bbps_ref}"` at settlement time — see `mark_paid`'s docstring
  for why reusing that field, rather than adding a new column, is safe: after
  a bill is paid nothing reads `source_ref` for its original creation-time-key
  purpose anymore).
- Neither → `"manual"` (user clicked "Paid").

Without this, an Amazon-Pay-auto-settled bill and a manually-marked one were
indistinguishable in the UI (`paid_txn_id` is null in both cases) — found
while verifying the auto-detection feature actually worked end-to-end on real
data.

**Real bug found + fixed while building this (2026-07-26):** every real click
of "Paid"/"Dismiss" on `/bills` 500'd. `bills.updated_at` has
`onupdate=func.now()`, so the `UPDATE` these routes commit marks it expired;
`_to_read()` then reads `bill.updated_at` as a plain sync attribute access,
which crashes with `MissingGreenlet` outside an explicit async
`db.refresh()`. No existing test caught this — every other bills test calls
`mark_paid`/`dismiss`/`upsert_bill` directly at the repo layer, never through
the actual HTTP route, so `_to_read()` was never exercised post-commit in a
real request. Fixed by adding `await db.refresh(bill)` right after
`db.commit()` in both `patch_bill` and `create_bill` (the latter's
conflict-update branch of `upsert_bill` hits the same hazard). Regression
tests in `tests/api/test_bills_route.py` exercise the real route via the
`client` fixture specifically to catch this class of bug going forward.

## Sources (how a bill gets created)

| Source | `source` | Where |
|---|---|---|
| CC statement | `email` / `manual` | `statement_ingest._run_ingest` → `upsert_bill(kind="cc_statement")` from `parser.statement_summary()` (CC PDF parsers). Works for both browser upload and Gmail attachment. |
| Recurring/subscription | `recurring` | `materialize_recurring_bills` — refreshes the persisted `recurring_series` (no-LLM sync) then materializes the trusted ones (high-confidence `active`, or user-`confirmed`) whose `next_expected` is within `LOOKAHEAD_DAYS`. `source_ref = "{kind}:{merchant_key}"`. See `docs/ctx/recurring.md`. |
| Manual | `manual` | `POST /v1/bills`. |

Dedup / idempotency: `upsert_bill` keys on `UNIQUE(person_id, kind, biller, due_date)`.
Re-ingest refreshes amounts but **never resets** a paid/dismissed status — **except**
when the bill was auto-reconciled to a specific bank transaction (`paid_txn_id`
set) and the refreshed amount rose enough that the transaction no longer
plausibly covers it (`_amount_increased_materially`, same tolerance as
`services/bills.py::_amounts_match`): that transaction can't have paid a total
it never matched, so `upsert_bill` reopens the bill (clears `paid_txn_id`/
`paid_at`) instead of silently hiding a real balance behind a stale "paid".
This check is **one-directional** — a revision *down* never reopens the bill,
since a payment that covered the old, larger amount still covers a smaller
corrected one (and reopening it would be counterproductive: `reconcile_bills`'s
overpayment ceiling means the old payment likely couldn't even re-match to get
back to "paid"). A manually-marked-paid bill (`paid_txn_id` is `None` — no
specific transaction to invalidate) is never touched by this, regardless of
amount changes.

**Real bug found 2026-08-03** (reported as "the Amazon Pay ICICI Bank Credit
Card bill isn't detected" — it was never about the reminder-email skip, see
below): an ICICI `cc_statement` bill (`biller="ICICI Bank ••5008"`, due
2026-08-20) showed `status="paid"` with `paid_at` and a `paid_txn_id` dated
**three weeks before** the statement period had even closed — auto-settled
against a transaction that matched some earlier, smaller `amount_due` this
same `(person, kind, biller, due_date)` row must have had at an earlier point,
before this exact bug (the pre-fix `upsert_bill`) silently bumped the amount
to the real, final statement total (₹64,872.40) while carrying the old "paid"
flag forward — never resurfacing as due despite genuinely being unpaid.
Root-caused via the live MCP `get_bills`/`search_transactions` tools (no
direct DB access in that session): every plausible on-card or cross-account
transaction within the reconcile window was ruled out as a tight match for
₹64,872.40, which only makes sense if the transaction actually settled a
*different, smaller* `amount_due` that later got overwritten in place. Fixed
in `upsert_bill` (`api/repos/bills.py`) as described above; regression tests
in `tests/api/test_bills.py` (`test_reingest_reopens_paid_bill_when_amount_materially_changes`,
`test_reingest_minor_amount_revision_keeps_paid_status`,
`test_reingest_does_not_reopen_manually_paid_bill`,
`test_reingest_amount_decrease_keeps_paid_status`).

**`biller` must include the card's last4 for `cc_statement` bills** (`statement_ingest._run_ingest`
appends `summary.last4` when present: `"Axis Bank ••1689"`, not just `"Axis Bank"`).
Every CC PDF parser's `bank_name` is generic per *bank*, not per *card* — without
last4 in the key, two different cards from the same bank whose statements happen
to fall due on the same date collide into one row, and the second upsert silently
overwrites the first's `amount_due`/`account_id` (hit in prod: two Axis cards both
due 08-07 — one statement's bill was clobbered and had to be manually recovered).

## Reconciliation (`reconcile_bills`)

Sweep-based (not a per-txn matcher hook). For each open bill it scans recent
transactions and marks paid + links `paid_txn_id`:

- **cc_statement**: a `cc_payment` on the bill's `account_id`, dated within the
  due-date window (−45d…+15d), magnitude between `min_due` (or 50% of total)
  and `MAX_OVERPAYMENT`=1.2× the total. Picks the payment closest to the full
  statement total among that range. **Fallback** if nothing matches on-card:
  a `cc_payment`-tagged *debit* on any of the person's *other* holdings,
  within the same date window, amount ≈ `amount_due` (`_amounts_match`, tight
  — not the loose on-card band). Covers third-party bill-pay apps (CRED,
  Paytm, PhonePe UPI-to-card) that post the payment as an outgoing debit on
  the source account rather than an incoming credit on the card, when the
  issuer doesn't also send its own card-side confirmation (hit in prod
  2026-07-24 — a CRED payment from a savings account never matched until
  this fallback was added). The tighter amount check matters here: an
  unrelated debit from another account is far less inherently trustworthy
  than a credit landing directly on the card.
- **utility / subscription**: an outflow whose `recurring.normalize_merchant`
  key matches `biller` (substring either way) and amount ≈ `amount_due` (±2% / ₹1),
  within ±7d of the due date.

**Real bug found 2026-08-17** (user: "why is HDFC credit card is automatically
marked paid when I haven't paid anything?"): a ₹30,274 HDFC `cc_statement`
bill (due 09-04) got auto-marked paid against a ₹25,534 payment that really
belonged to a different, *already-closed* bill (the previous cycle, due
08-04, amount_due exactly ₹25,534) — a genuine 18.6% amount mismatch that
should never have matched. Root cause: a card statement lists your own
payments as line items *within whichever cycle they were posted*, so a
payment intended to settle one cycle's due amount can land in the ledger
weeks later, tagged with a date that falls inside the *next* cycle's
matching window (`due_date −45d…+15d` — the two bills' windows overlap by
design, see `_find_payment_for` above). If the older bill was already closed
by then (here: manually marked paid by the user out of impatience, since the
real settling transaction hadn't been ingested yet — no `paid_txn_id` was
ever recorded for it), `reconcile_bills` never learns that payment "belongs"
to it. The newer bill's own on-card band (`floor`=min_due, `ceiling`=1.2×
total) is loose enough to admit the same payment anyway, and since nothing
better was available (the newer bill's *real* payment doesn't exist yet —
statements arrive weeks before their due date, long before the user actually
pays), the stale payment gets wrongly claimed. **Fixed** by comparing a
candidate against every *other* `cc_statement` bill on the same card,
regardless of status — `api/services/bills.py::_fits_sibling_better` rejects
a candidate for `bill` if it's a *tight* (`_amounts_match`, ±2%/₹1) fit for a
different bill's `amount_due` while not itself being a tight fit for `bill`'s
own total (₹25,534 exactly matches the older bill, and is nowhere near a
tight match for ₹30,274). `reconcile_bills` fetches these siblings once per
sweep (`siblings_by_account`, keyed by `account_id`) since the polluting bill
here was no longer `open` and so wasn't already in scope. Considered running
reconcile only on the fixed daily sweep instead of also inline-per-ingest —
rejected: the overlap that causes this is about *data state* (two bills'
windows genuinely overlapping), not *timing* relative to ingest, so a fixed
interval would hit the exact same wrong match, just up to 24h later, while
also losing the legitimate same-day auto-settle UX for the common (correct)
case. Regression test `test_open_bill_does_not_absorb_a_different_already_paid_bills_payment`
in `tests/api/test_bills.py`.

**Lookback is anchored to the oldest open bill's due date**, not a fixed
window from today (`min(oldest_due - 45d, today - _RECONCILE_LOOKBACK)`) —
a bill that's gone unreconciled for months still needs its real, equally-old
payment to be visible. **A transaction can only settle one bill per sweep**
(`claimed: set[UUID]`, checked before each bill's search). Both guard a real
incident: with a fixed 60-day window, an old bill's true payment aged out,
so the matcher fell back to the only thing left in-window — a *different*
bill's payment — and nothing stopped that transaction from being claimed
twice (one correct link, one bogus one) in the same sweep. The overpayment
ceiling is the other half of that fix: without it, a bill with no real
payment yet in the system would force-match the closest available
transaction even if it was 5× too large, rather than correctly staying open.

The `cc_payment` filter trusts `txn_type` as-is — it has no independent check
that a transaction is *actually* a bill settlement beyond that field. Hit in
prod (2026-07-22): a UPI purchase ("GANPATI MOTORS", a fuel payment) had been
mis-`user_category`'d to `"Credit Card Payment"` at some point, which flips
`txn_type` to `cc_payment` via `resolve_txn_type` — the next `reconcile_bills`
sweep then happily matched it (amount fell inside the min_due↔1.2× band) and
force-settled an unrelated, genuinely-unpaid statement bill within seconds of
its creation. No amount of amount/date-window tuning here would have caught
this — the transaction's own categorization was wrong, so the bug is really
upstream. No systemic fix applied; a scan of all other paid `cc_statement` bills for the same
paid-amount-far-below-`amount_due` pattern found no other occurrences.

`mark_paid`'s `paid_at` defaults to "now", which is right for a manual mark,
but `reconcile_bills` always passes the matched transaction's own `txn_date`
instead — otherwise a backlog swept for the first time stamps every bill
"Paid on {today}" regardless of when the real payment happened.

Called from three places: `run_bills_job` (daily sweep), inline in
`statement_ingest` right after a CC bill is upserted (settles an
already-recorded payment), and inline right after **every** ingest entry
point (SMS `api/routes/v1/ingest.py`, email `email_ingest.py`, statement
`statement_ingest.py` again post-loop) on `status == "inserted"` — so a
same-day CC payment auto-settles its bill immediately instead of waiting for
the next 03:00 sweep. `reconcile_bills` is idempotent/cheap (one person's
open bills + 60d txn window), so calling it per-ingest is safe.

## Digest (`bill_digest`)

Once/day per person (inside `run_bills_job`, after reconcile), composes a
single LLM sentence from plain-Python signals — due-this-week total,
overdue count, and amount anomalies (>`ANOMALY_THRESHOLD`=25% above a
biller's trailing average: last 3 paid bills for `cc_statement`/`utility`,
or the matching `recurring_series.typical_amount` for `subscription`). The
LLM (`categorization.complete_text`, same Gemini/Haiku provider as
categorization) only phrases the sentence — never invents the numbers.
Returns `None` (silently) if nothing's notable or no LLM key is configured.
Cached in `bill_digests` (one row per person, migration `0016`) so it's
computed once/day, not per page load. Read via `GET /v1/bills/digest`.

## Daily job

`run_bills_job` — APScheduler `CronTrigger(hour=3)`, Redis-`locked`
(`api/main.py` lifespan). Per person: `materialize_recurring_bills` +
`reconcile_bills` + `bill_digest` (cached if non-empty).

## API (`api/routes/v1/bills.py`, prefix `/v1/bills`)

- `GET /v1/bills[?kind=]` → open bills **plus** anything settled in the last
  `repo.RECENTLY_SETTLED_DAYS` (30) days (`repo.list_recent`), with derived
  `display_status` + `days_until_due`. A bill that's just paid/dismissed
  doesn't vanish immediately — it stays visible long enough to show
  `paid_at`/`paid_txn_id` provenance, then ages out.
- `GET /v1/bills/digest` → `{text}` — today's cached digest sentence, or `null`.
- `GET /v1/bills/summary` → counts/totals for the dashboard card (open bills only).
- `POST /v1/bills` → manual bill (`source="manual"`).
- `PATCH /v1/bills/{id}` `{status: "paid"|"dismissed"}`.

## Web page layout (`web/app/(app)/bills/`)

Not status-first anymore — category-first. A "Needs attention" strip at the
top surfaces every overdue bill regardless of category (so nothing urgent
gets buried in a category section you don't check often); below that, one
collapsible section per category (`category-section.tsx`, a client component
— default expanded, empty categories hidden entirely), each internally sorted
overdue → due_soon → upcoming → paid/dismissed. `bill-categories.ts` is the
single source of truth for category metadata (label + icon + `categoryOf()`
fallback) shared between the page and the add-bill form's category dropdown.

**RSC gotcha hit building this**: `BILL_CATEGORIES`' icons are Lucide
component references (functions) — passing one as a prop from the (server)
page into the (client) `CategorySection` crashes with "Functions cannot be
passed directly to Client Components" (React Server Components only allow
plain data or *already-rendered* elements across that boundary, never a bare
component/function reference). Fixed by rendering the icon server-side
(`<Icon className="..." />`) and passing the resulting JSX element in, not
the component itself.

## Key files

| File | Purpose |
|---|---|
| `api/models/bills.py` | `Bill` model (migration `0014`; `category` added in `0025`) |
| `api/models/bill_digest.py` | `BillDigest` model — one cached row per person (migration `0016`) |
| `api/repos/bills.py` | `person_id`-scoped repo: `upsert_bill`, `list_open` (sweep-only), `list_recent` (API read path), `list_recent_paid` (anomaly comparison), `get_bill`, `mark_paid`, `dismiss` |
| `api/repos/bill_digests.py` | `get_today` / `set_today` for the cached digest |
| `api/services/bills.py` | derived status, recurring materializer, reconciliation, `settle_bill_by_account`, `bill_digest`, `run_bills_job` |
| `api/routes/v1/bills.py` | routes, `_to_read`, `_paid_via` |
| `api/schemas/bills.py` | `BillRead` / `BillsSummary` / `BillCreate` / `BillPatch` / `BillDigestRead` |
| `web/lib/bill-categories.ts` | `BILL_CATEGORIES` metadata + `categoryOf()` fallback — shared by the page and the add-bill form |
| `web/app/(app)/bills/page.tsx` + `category-section.tsx` + `bill-actions.tsx` | `/bills` page (Needs-attention strip + collapsible category sections + digest line) + collapsible-section client component + mark-paid/dismiss/add-bill client actions |
| `web/app/page.tsx` | dashboard "Upcoming & Overdue" card |
| `tests/api/test_bills.py` | reconcile + materialize + status + `list_recent` + `bill_digest` tests |
| `tests/api/test_bills_category.py` | `category` persistence + `paid_via` derivation tests |
| `tests/api/test_bills_route.py` | real-HTTP-route regression tests for the `db.refresh()` bug above |

## Utility bill notification emails (Amazon Pay + Airtel)

`kind="utility"` bills also come from HTML-body *notification* emails — no
attachment, no bank transaction — handled by `parsers/bill_email_parser.py`
and routed in `email_ingest.py` via `_is_bill_notification_sender()` /
`_process_bill_notification()`, checked **before** the statement-attachment
branch in both `process_message` and `reconcile_message` (Airtel's payment
receipt carries an unrelated PDF attachment that would otherwise be wrongly
routed into the bank-statement path).

**Amazon Pay (Bharat Connect/BBPS)** — `no-reply@amazonpay.in` sends a generic
"Payment Reminder" subject for *every* bill type it handles (electricity, gas,
and its own Amazon Pay ICICI CC bill all use the identical subject), so the
category only ever appears in the intro sentence's free text ("Your
{category} bill payment is due on {date}" / "...due tomorrow" / "...due
today" — the two date-less variants compute `due_date` as msg-date+1/msg-date
since there's no date field elsewhere in that template). A **payment result**
email's subject does name the category directly ("Your Electricity bill
payment for Rs.X is successful"). Only `electricity`/`gas` are in
`_CATEGORY_ALIASES` so far (confirmed from real samples) — Amazon Pay's own
"Amazon Pay ICICI Bank Credit Card" reminder shares this exact template family
but is a multi-word category deliberately left unmapped, so it's silently
skipped rather than creating a duplicate bill (that card's already tracked via
the CC statement pipeline). Extend `_CATEGORY_ALIASES` once a real
broadband/DTH/postpaid sample confirms the label text — don't guess ahead of
one.

The **account identifier's label wording varies per biller** ("Account
Number" / "CA Number" / "Customer ID", confirmed across 3 real billers) but
its *position* in the reminder's table (right after the biller name + amount,
before "Pay Now") is stable — `parsers/bill_email_parser.py::_flat_cells`
extracts an ordered, nesting-flattened nested list of cell text and indexes
positionally from the "Due for"/"Amount" header row, rather than matching on
label text. Confirmed against real samples that this is the *same value* as
the payment-result email's "Subscriber Id" field — that's the join key
`settle_bill_by_account` (`api/services/bills.py`) uses to mark a bill paid
directly from Amazon Pay's own success email (via
`Bill.biller LIKE '%••{account_ref}'`), no bank-transaction cross-check
needed since it's a first-party confirmation from the same processor that
made the payment. `paid_txn_id` stays `None` on that path — the existing
`reconcile_bills` merchant/amount sweep still runs independently and picks up
the *bank-side* debit separately, and also covers a bill paid through a
channel other than Amazon Pay. A payment-result subject saying "has failed"
is parsed but deliberately produces no state change — the bill just stays
open, same as if the email had never arrived. **Landmine**: every Amazon Pay
HFC (bill-payment) email's `text/plain` MIME part is a stale, wrong template
("We are sorry that your Electricity bill payment ... has failed") reused
verbatim regardless of the real category/status — confirmed on an actually-
successful Gas payment. `extract_html_body()` reads the `text/html` part
specifically and never falls back to plaintext, unlike
`parsers/email_parser.py::extract_email_body` (bank alerts) which prefers
plaintext.

**Airtel** sends its own Wi-Fi/Mobile bill emails directly (`ebill@airtel.com`,
no Amazon Pay involved) — the connection id in the *subject*
("01115525064_wifi", "88007XXXXX") is used as `account_ref` rather than the
body's separate "Account Number" table field, simpler to extract and just as
stable per-connection. Its payment-receipt email (`update@airtel.com`) has no
account reference in the body at all — only an amount — so that one can't use
`settle_bill_by_account`; it just triggers the existing `reconcile_bills`
amount+date merchant sweep instead.

`biller` gets the account ref appended (`"BSES Rajdhani Power Limited
••153710077"`, `"Airtel Wi-Fi ••01115525064_wifi"`) — same last4-collision
fix already applied to `cc_statement` bills (see above), needed here for the
same reason: two different utility accounts can share a biller name and, in
principle, a due date.

Status vocabulary for this path deliberately doesn't reuse `"inserted"` (that
means a *transaction* row landed, elsewhere in the activity feed) — a
reminder returns `"bill_created"`, a settled payment returns `"reconciled"`.

**Batch ordering (fixed 2026-08-01)**: `settle_bill_by_account` only settles a
bill that already exists — if the reminder and its payment confirmation land
in the same poll window (user pays right after being reminded), processing
the confirmation before the reminder finds nothing to settle and permanently
logs `"skipped"` (no automatic retry — `reconcile_message`/
`replay_skipped_emails.py` are manual-only). Gmail's `messages.list` returns
newest-first, and `sync_connection()` used to process in that order, so the
(chronologically later) confirmation always landed before the reminder within
a batch. Found on a real DHBVN ₹10,894 payment: confirmation skipped, reminder
landed 5s later same batch, only a manual reconcile 8 minutes on caught it.
Fixed by reversing the batch to oldest-first in `sync_connection()`
(`email_ingest.py`) — a one-line ordering change, no settlement logic touched.

## Future

- Loan EMIs: fall out of recurring mandates or utility parsers.
- More Amazon Pay bill categories (broadband, DTH, mobile postpaid/prepaid) —
  same template family, needs real samples to confirm category label text and
  add to `_CATEGORY_ALIASES`.
- LPG cylinder bookings: no email trace found in a real inbox audit — likely
  SMS-only for most providers (already-covered ingest path) or not applicable
  to this user.
