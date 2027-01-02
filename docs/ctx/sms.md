# SMS / Ingest / Matcher context

## Flow
Android SMSReceiver → OTP filter → SMSWorker → `POST /v1/ingest/sms` (X-API-Key)
→ auth → `parse_sms()` → account resolver → `match_or_insert()` → `apply_rules()`

## Auth — per-user token (`api/routes/v1/ingest.py::_resolve_ingest_person`)
- `X-API-Key` is a **per-person** `persons.sms_ingest_token` (migration 0012) →
  identifies the user; `resolve_account` is scoped to that person so two users with
  the same card last4 never cross.
- **Legacy fallback**: if the key isn't a token but equals the global
  `settings.sms_ingest_api_key`, person is inferred from the matched holding (old
  behavior). Drop the global key once every device is on a per-user token.
- Token minted lazily on first view; managed in Settings (reveal / copy / regenerate)
  via `GET /v1/ingest/sms/token` + `POST /v1/ingest/sms/token/rotate` (session auth).
  Repo: `api/repos/persons.py` (`get_by_sms_token` / `ensure_sms_token` / `rotate_sms_token`).

## Matcher tiers (`api/services/matcher.py`)
- **Tier 0** (deterministic): same `txn_ref` + same direction → merge
- **Tier 1** (cross-source only, one side must be SMS): same account + signed amount + date ±3d, exactly 1 candidate → merge
- Both refs present and different → skip Tier 1 (different events)
- Multiple Tier-1 candidates → insert separately (bias against false merge)

## Outcomes
- `inserted` — new row. A real-amount bank SMS is `is_pending=False`, `confidence="confirmed"`. Incomplete forex alerts stay pending.
- `merged` — statement upgraded SMS row: amount/date/description overwritten, `confidence="confirmed"`, `observation_count` incremented
- `duplicate` — same or lower authority, only `observation_count` incremented

## Account resolver (`api/services/account_resolver.py`)
- CC: `metadata_["last4"] == last4` where `holding_type="credit_card"`
- Savings: `metadata_["account_number"] LIKE "%last4"` where `holding_type="savings_account"`
- Optional `person_id` scopes the lookup to one user (passed by SMS token path + email ingest)
- Kotak holdings don't exist in DB yet → returns `unresolved_account`

## Parser (`parsers/sms_parser.py`)
Primary hand-written patterns: HDFC CC/savings, Axis CC/savings, Kotak savings,
ICICI savings/CC, IDBI savings (`_parse_idbi`), plus the wallet parsers below.
Fallback: axios `data/sms-ref-data/rules.json` (240+ patterns, loaded lazily, absent = disabled),
then the strict generic fallback (past-tense verb + INR amount + account mask ≥ 4 digits, trailing 4 used).
Reference extraction: `parsers/reference.py::extract_reference_value` — normalized uppercase, no punctuation.

**IDBI Bank (`VM-IDBIBK-S`)** — salary/Net Banking credits such as
`"IDBI Bank A/c NN26953 credited for INR 84800.00 through Net Banking. Bal INR 84800.63 (incl. of chq in clg) as of 03 DEC 18:49 hrs."`
- account mask is `NN` + 5 digits → last-4 `6953`, `account_kind="savings"`, `bank="idbi"`.
- `as of DD MON HH:MM hrs.` has no year → inferred from `received_at`, rolling
  back a year when the month is ahead of the receipt month (31-DEC alert on 01-JAN).
- post-transaction balance from `Bal INR ...`; `through <channel>` narration is
  a rail (Net Banking/UPI/NEFT/…) → `merchant=None`, anything else becomes the merchant.
- informational IDBI notices (strike/downtime) return `None` → `skipped`.
- The sender must be on the allowlist: default `sms_sender_rules` includes
  `idbibk` (`api/repos/sms_sender_rules.py` + migration 0049 seeds existing persons);
  Android only forwards senders present in `GET /v1/ingest/sms/senders`.

**CC payment-received acks are parsed, not skipped** (`_parse_hdfc` pattern 3,
`_parse_axis` pattern 2) — needed because payments routed through a third-party
app (e.g. Cred) never produce an originating-account debit SMS at all; the
bank's own "payment received on your card" ack is the *only* signal FinOS will
ever see for those, and `reconcile_bills` requires a `cc_payment` txn on the
card holding itself to settle a `cc_statement` bill. HDFC sends this as two
SMS for the same payment — only the one with `Ref#` is parsed (authoritative,
dedupable); the no-ref one is a redundant confirmation and still returns
`None`. The Axis pattern is built from a remembered phrase + the rules.json
hint below, **not yet verified against a real sample** — re-check if it
doesn't match a live message.

**Known dormant bug in the axios fallback, not fixed**: `_axios_fallback`'s
direction detection only handles `data_fields.transaction_type` when it's a
dict (`{"type": ...}` or `{"group_id": ...}`) — but every single one of the
1736 transaction patterns in `rules.json` stores it as a bare string instead
(`"credit"`, `"debit_card"`, `"upi"`, `"bill_pay"`, etc.). That branch is
therefore 100% dead code: any SMS that reaches the fallback always falls
through to `else: continue` for every pattern and returns `None`. The fallback
has likely never actually parsed anything. Fixing this properly needs the
semantics of all 13 distinct string values nailed down per bank (several —
`upi`, `net_banking`, `bill_pay`, `cheque`, `ecs`, `balance`, `default` — don't
encode direction in the name at all, so guessing wrong risks silently
mis-classifying real debits as credits) — deferred as its own piece of work
rather than rushed alongside the CC-payment-ack fix above.

## Android app
- `SMSReceiver.kt` — OTP filter: `(?i).*\b(password|otp|verification|activation|passcode|osp|netsecure)\b.*`
- `SMSWorker.kt` — posts `{body, sender, received_at}` with `X-API-Key` header
- API key in `local.properties` as `SMS_INGEST_API_KEY` (never commit) — set this to
  **your per-user token** from Settings → SMS Webhook (regenerating there invalidates
  the old value, so update the app after rotating)
- `BuildConfig.SMS_INGEST_API_KEY` via `build.gradle.kts`
