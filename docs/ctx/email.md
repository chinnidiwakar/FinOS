# Gmail / Email Ingest context

> **Auth is now per-profile.** Gmail credentials come from the `connections`
> table (one google connection per profile), NOT the global `GMAIL_*` env vars.
> See `docs/ctx/connections.md`. The job iterates every active, auto-syncing
> google connection. `GMAIL_*` env vars are legacy (seed only).

## Flow

APScheduler job (every 5 min, registered in `api/main.py` lifespan)
  → for each active google connection (`repo.list_active_by_provider("google")`),
    build a `GmailClient` from its decrypted refresh token
  → `GmailClient.list_new()` q = bank-sender allowlist + `-label:finos/processed` + `newer_than:3d`
  → `email_messages` table check (dual-layer idempotency: table + Gmail label)
  → for each new message:
      - parse RFC822 → `parsers/email_parser.py::parse_email_raw()`
      - resolve account: `api/services/account_resolver.py::resolve_account()`
      - `api/services/matcher.py::match_or_insert(source="email")`
      - record row in `email_messages` (status, txn_id, error)
      - Gmail: add label `finos/processed` (or `finos/error`)

**Statement PDF attachments (implemented):** if a message has a `.pdf` attachment,
`_extract_attachments(raw)` pulls bytes directly from the RFC822 message (no extra API call needed
since `get_raw()` returns the full message). `_process_statement_attachment()` derives the bank from
the sender domain, extracts `last4` from subject/filename (IDBI filenames ending `_<last6>.PDF` also
supply last4 for IDBI senders only), loads DOB + per-holding override from the vault
(`api/repos/statement_secrets`), generates candidate passwords via
`api/services/statement_password.candidate_passwords()` (plus `extras` — non-derivable identifiers
such as an IDBI Customer ID harvested from the message body/subject or holding metadata), and
delegates to `api/services/statement_ingest.ingest_statement_bytes()` which tries each password
until a parser matches. Both transaction rows and the bill record are written atomically. When IDBI
unlocks, the working password is persisted as that holding's override so later statements unlock
even without it in the email; an unresolved IDBI unlock records an actionable "set your Customer ID
as the statement password override" error instead of the raw candidate-count message.
No attachment → falls through to the existing `_process_txn_alert()` path.

**Bill notification emails (implemented):** checked *first*, before the
statement-attachment branch — `_is_bill_notification_sender()` matches exact
sender addresses (Amazon Pay's Bharat Connect/BBPS bill reminders/confirmations,
Airtel's own Wi-Fi/Mobile bill + payment-receipt emails), not whole domains.
Has to run before the attachment check because Airtel's payment-receipt email
carries an unrelated PDF attachment that would otherwise be routed into the
bank-statement path (`bank="unknown"` for airtel.com → unresolved). These are
HTML-body notifications, not bank transaction alerts or statement attachments
— `parsers/bill_email_parser.py` extracts the bill/reminder/payment data and
`_process_bill_notification()` upserts/settles the corresponding
`kind="utility"` bill directly (never inserts a transaction). See
`docs/ctx/bills.md`'s "Utility bill notification emails" section for the full
parsing/reconciliation design, including the plaintext-MIME-part landmine
these senders have.

**Account-kind resolution (fixed 2026-06-20):** `_process_statement_attachment()`
used to hardcode `resolve_account(db, last4, "cc", ...)` — meaning it could
*never* resolve a savings-account statement attachment, since `resolve_account()`
only matches within one kind. Now tries `"cc"` first, then `"savings"` as a
fallback (last4 alone doesn't say which kind a statement attachment is for).
Found while root-causing why Kotak savings statements always landed as
`skipped`/`unresolved_account` (see CLAUDE.md 2026-06-20) — Axis/HDFC CC
statements masked the bug since they're genuinely CC. `_BANK_SENDER_MAP` /
`_BANK_INSTITUTION_HINTS` also gained a `kotak` entry, and `_LAST4_RE` gained
an alternative for single-`X`-prefixed masks (`"Kotak A/c X3703"` — some
banks only mask with one `X`, not a run of `XX`/`XXXX`).

**No-last4 fallback was CC-only (fixed 2026-06-25):** when a statement
attachment's subject/filename reveal *no* last4 at all (HDFC's "Combined
Email Statement", Axis's "Interactive One Glance Statement" relationship
statement — neither identifies an account in the subject), the fallback
matched only against `holding_type == "credit_card"`
(`_resolve_cc_by_bank`), so a savings-only relationship statement could never
resolve no matter how many sources fetched it. Renamed to
`_resolve_account_by_bank(..., holding_type)` and the caller now tries
`"credit_card"` then `"savings_account"`, same try-both pattern as the
has-a-last4 branch above it. Also added `hdfcbank.net` to
`_BANK_SENDER_MAP` — HDFC's combined statement comes from
`hdfcbanksmartstatement@hdfcbank.net`, a different domain from its CC/alert
sender (`hdfcbank.bank.in`), so it was being classified `bank="unknown"` and
could never resolve via the institution-name fallback regardless of holding
type. New parsers: `hdfc_combined_statement_pdf.py` (password = HDFC
Customer ID, a per-holding override — doesn't fit the name/DOB scheme) and
`axis_relationship_statement_pdf.py` (password = the existing Axis name+DOB
scheme, unchanged). See `docs/ctx/parsers.md`'s quirks section for the parser
layout details.

**Correction (2026-06-25, found while verifying the above on prod):** the
`hdfcbank.net` sender-domain theory above was wrong — checked the real
`email_messages` rows after deploy and the combined statement actually comes
from `hdfcbanksmartstatement@hdfcbank.bank.in`, the *same* domain as HDFC's
CC/alert sender, which was already in `_BANK_SENDER_MAP`. Bank classification
was never the problem. The real remaining bug: with no last4, the no-last4
fallback committed to the **first** resolved candidate (CC before savings)
without checking whether it actually decrypted/parsed — a person with
exactly one HDFC CC always "won" that resolution even when the real
attachment was the savings relationship statement, so password derivation
used the CC's name+DOB scheme instead of the savings holding's Customer-ID
override, and the statement failed with "no parser matched ... password(s)"
every time. Fixed by trying ingestion against *each* candidate account in
priority order, falling through to the next candidate on a `ValueError`
(wrong account picked) and only returning `"error"` once every candidate has
been tried and failed. A real password/parser match — even with 0 new rows
on an idempotent re-run — is terminal and doesn't fall through further.

**Scapia Federal Credit Card — sender classification only (2026-06-25):**
discovered via the 1-year discovery scan that this co-branded card (issued by
Federal Bank, `@federalbank.co.in`) had been arriving since at least 2025-07
and classifying as `bank="unknown"` — every statement/alert email landed
`skipped`. Added `federalbank.co.in → "federal"` to `_BANK_SENDER_MAP` /
`_BANK_INSTITUTION_HINTS`, and the statement sender (`scapiacards@
federalbank.co.in`) to `_POLL_QUERY` so future statements are picked up by
the regular 5-min poller, not just the 1-year manual discovery sync. **Parser
not yet built** — the statement PDF (confirmed real attachment, ~500KB) is
password-protected with a scheme that doesn't match any existing bank's
name+DOB/last4 derivation; the email says to find it under Card Controls in
the Scapia app, so it needs a per-holding override from the user (same shape
as HDFC's Customer-ID override) before a parser can be written and tested
against real decrypted content. No `holding` exists for this card yet either
(last4 unknown until the PDF is opened) — both blocked on the user supplying
the password.

## Email source semantics

| Field | Value |
|---|---|
| `source` | `"email"` |
| `is_pending` | `False` (email is bank-authoritative, not provisional) |
| `confidence` | `"confirmed"` |
| Authority | 1 (same as SMS) — statement wins on merge, overwrites description_raw |

## Dedup tiers

- **Tier 0** (deterministic): same `txn_ref` + same direction → merge. UPI/NEFT refs extracted via `parsers/reference.py::extract_reference_value`.
- **Tier 1** (fuzzy): same account + signed amount + date ±3d, one side must be SMS **or email**, exactly 1 candidate → merge. This is the key fix for no-ref card-swipe alerts.
- **email↔email or statement↔statement**: Tier-1 never fires (cross-source guard).

## Email parser (`parsers/email_parser.py`)

Patterns built from real email samples (sampled 2026-06-06/13):

| Bank | Sender | Pattern | Type |
|---|---|---|---|
| HDFC | `alerts@hdfcbank.bank.in` | `Rs.{amt} is debited from...Credit Card ending {last4}...UPI transaction reference no.: {ref}` | CC UPI debit |
| Axis | `alerts@axis.bank.in` | subject: `INR {amt} spent on credit card no. XX{last4}` | CC purchase |
| Axis | `alerts@axis.bank.in` | subject: `INR {amt} was debited from your A/c no. XX{last4}` | Savings debit |
| Axis | `alerts@axis.bank.in` | subject: `INR {amt} was credited to your A/c no. XX{last4}` | Savings credit |
| Axis | `AxisBank.Alerts@axis.bank.in` | `NEFT Txn. with Ref. no {ref} for Rs. {amt} has been credited/debited` | NEFT |
| Axis | `alerts@axis.bank.in` | body: `A/c no. XX{last4} has been debited/credited with INR {amt} on {date} by {ref}` | Burgundy savings debit/credit |
| ICICI | `credit_cards@icici.bank.in` | `ICICI Bank Credit Card XX{last4} has been used for a transaction of INR {amt} on {date}. Info: {merchant}` | CC purchase |
| ICICI | `credit_cards@icici.bank.in` | `received payment of INR {amt} on your ICICI Bank Credit Card account ... {last4} on {date}` | CC payment |

Body extraction (`extract_email_body`): walks all MIME parts, prefers `text/plain`, falls back to HTML-stripped `text/html`; uses `get_payload(decode=True)` for base64/QP. `_HTMLStripper` skips `<script>`/`<style>` content.

Non-transaction emails (marketing, security alerts) return `None` — filtered by `_is_txn_email()` subject/body check (scans first 2 000 chars).

Add new banks: implement `_parse_<bank>()`, add `_bank_from_sender()` routing, add real-email test cases in `tests/parsers/test_email_parser.py`.

## Gmail OAuth setup

Per-profile now: users click **Connect** on `/connections` (web Authorization-Code
flow). See `docs/ctx/connections.md` for the Web OAuth client + redirect URI
setup. The legacy one-time desktop flow (`scripts/gmail_authorize.py` →
`GMAIL_REFRESH_TOKEN`) survives only for the seed (`scripts/seed_gmail_connection.py`).

## Key files

| File | Purpose |
|---|---|
| `api/services/gmail_client.py` | Gmail API wrapper (list, fetch raw, label) |
| `api/services/email_ingest.py` | Orchestrator + APScheduler job entry point |
| `api/services/account_resolver.py` | Shared `resolve_account(last4, kind)` — used by SMS + email |
| `api/services/statement_ingest.py` | Shared statement parse loop — used by browser upload + email attachments |
| `parsers/email_parser.py` | Bank-specific regex parsers |
| `parsers/bill_email_parser.py` | Amazon Pay (Bharat Connect/BBPS) + Airtel bill notification parsers |
| `parsers/reference.py` | UPI/NEFT/IMPS ref extractor (shared with SMS) |
| `migrations/versions/20260606_0006_email_messages.py` | `email_messages` + `app_state` tables |
| `scripts/gmail_authorize.py` | One-time OAuth flow |

## Env vars

Connection-driven now — see `docs/ctx/connections.md` (`GOOGLE_OAUTH_CLIENT_ID/
SECRET`, `PUBLIC_BASE_URL`, `ENCRYPTION_KEY`). The `GMAIL_*` vars are legacy and
only feed the one-time seed.

## Future

- Statement PDF attachments (Phase 2): `_extract_pdf_attachments()` skeleton is in `email_ingest.py`
- Real-time Pub/Sub: `app_state` table stores `gmail_history_id` checkpoint — additive upgrade
- Kotak / ICICI parsers: add real samples → extend `parsers/email_parser.py`
