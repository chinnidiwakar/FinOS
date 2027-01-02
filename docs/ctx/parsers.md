# Parsers context

## Supported statement formats
| Bank | Format | Parser | Password scheme |
|---|---|---|---|
| ICICI CC | PDF (password-protected) | `icici_cc_pdf.py` | `name[:4].lower()+DDMM` (e.g. `roha1503`) |
| Axis CC (Select/Neo/…) | PDF (password-protected) | `axis_cc_pdf.py` | `name[:4].upper()+DDMM` (e.g. `ROHA1503`) |
| HDFC CC (Infinity/Infinia/…) | PDF (password-protected) | `hdfc_cc_pdf.py` | `name[:4].upper()+DDMM` (e.g. `ROHA1503`) |
| Axis savings | PDF, CSV | `axis_savings.py`, `axis_savings_csv.py` | — |
| HDFC savings | TXT (Net Banking) | `hdfc_savings_txt.py` | — |
| Axis CC (Select/MyZone/Neo) | XLSX (password = filename) | `axis_cc_xlsx.py` | filename stem |
| HDFC CC (Tata Infinity/Infinia) | CSV (`~\|~` delimiter) | `hdfc_cc_csv.py` | — |
| SBI savings | PDF (password = filename stem before first `-`) | `sbi_savings_pdf.py` | filename stem |
| UCO Bank savings | PDF (no password) | `uco_savings_pdf.py` | — |
| Kotak Mahindra savings | PDF (password-protected) | `kotak_savings_pdf.py` | `name[:4].lower()+DDMM` (e.g. `roha1503`, same scheme as ICICI) |
| HDFC savings (Combined Email Statement) | PDF (password-protected) | `hdfc_combined_statement_pdf.py` | **Customer ID** (not name+DOB — different from HDFC's other statement types; must be set as a per-holding password override) |
| Axis savings (relationship/One Glance statement) | PDF (password-protected) | `axis_relationship_statement_pdf.py` | `name[:4].upper()+DDMM` (same scheme as Axis CC) |
| CAMS / KFintech CAS | PDF (password user-defined) | `cams_cas_pdf.py` — **holdings snapshot, not transactions** | user-defined |
| HDFC PPF | PDF, no password (Net Banking) | `hdfc_ppf_pdf.py` — **holdings snapshot, not transactions** | — |
| IDBI Bank savings | PDF (password-protected) | `idbi_savings_pdf.py` | **Customer ID** (8-digit CIF) — from email body/subject or holding metadata, or learned as the holding override after a first successful unlock |

### Kotak savings quirks
- Use `page.extract_table()`, not plain `extract_text()` — the real grid lines
  let pdfplumber return every column (including blank Withdrawal/Deposit
  cells) at the correct index. Plain text extraction drops empty cells
  entirely, so a debit row's amount and credit row's amount would land in the
  same text position with no way to tell which column it came from.
- Detected via the `KKBK` IFSC prefix (Kotak's own name doesn't appear on
  page 1 — only on page 2's footer) + the `Chq/Ref. No.` table header.
- Password scheme was discovered empirically (root-caused a real "zero
  balance" bug — see CLAUDE.md 2026-06-20): it's `name[:4].lower()+DDMM`,
  same shape as ICICI, not documented anywhere by the bank. Confirmed against
  a real statement once the person's DOB was set in Settings.
- The "Chq/Ref. No." column has its own format (`UPI-<12 digits>`), distinct
  from the description's embedded UPI RRN — added as a new pattern to
  `parsers/reference.py` rather than reusing an existing one, since neither
  matched. Statement balance comes from page 2's "Account Summary" line
  (`Savings Account (SA): <opening> <closing>`), not page 1.

### HDFC Combined Statement / Axis Relationship Statement quirks
- Both are **relationship/wealth-summary** statements (savings + deposits +
  credit cards bundled into one PDF), not dedicated savings statements — sent
  monthly from a *different* sender than each bank's other statement types
  (`hdfcbanksmartstatement@hdfcbank.bank.in` for HDFC — same domain as HDFC's
  CC/alert sender, already mapped, not a separate `hdfcbank.net` domain as
  first assumed; `statements@axis.bank.in` / `statements@axisbank.com` for
  Axis). Root-caused via a real prod investigation (see CLAUDE.md 2026-06-25):
  the subject/filename reveal no account last4/suffix at all for either, so
  neither could ever resolve through the existing CC-only no-last4 fallback
  (`_resolve_account_by_bank`, formerly `_resolve_cc_by_bank` — generalized to
  accept a `holding_type` param so the same fallback now also matches by bank
  against a person's savings holdings).
- With no last4 to disambiguate, the no-last4 fallback tries each resolved
  candidate account (credit_card before savings_account) by actually
  attempting ingestion, not just picking the first non-null match — a person
  with exactly one CC for a bank would otherwise always "win" the ambiguous
  resolution even when the real attachment is a savings relationship
  statement (found live on prod: HDFC's combined statement kept resolving to
  the Tata Infinity CC, deriving the wrong name+DOB password instead of the
  savings holding's Customer-ID override, until this fell through correctly).
- HDFC's combined-statement UPI narration (`UPI-<masked vpa/acct>-<IFSC>-
  <12-digit ref>-<description>`) needed a new pattern in `reference.py` — the
  ref's hyphen-segment position varies (1-3 segments in, depending on how many
  name/VPA/IFSC tokens precede it), so the older zero-segment `UPI-(\d{12})`
  pattern never matched it. Found because of a real duplicate-insertion bug:
  with `txn_ref` empty, Tier-0 dedup couldn't recognize these as the same
  transactions already inserted via the older TXT-statement path, and
  statement↔statement pairs never get a Tier-1 fuzzy-match fallback either.
- Both use `extract_text()` line-by-line parsing, not `extract_table()` —
  pdfplumber's grid table detector finds no usable row boundaries for either
  document's transaction list (HDFC: collapses every row into one giant cell;
  Axis: doesn't detect the section as a table at all). A transaction line
  starts with the date and ends with exactly 3 trailing Indian-format decimal
  amounts (withdrawal/debit, deposit/credit, balance) on the *same* line;
  any line(s) immediately after that aren't a new date are narration
  continuation (long UPI/NEFT/ACH narrations wrap across multiple lines).
- HDFC's password is the **Customer ID** — a fixed numeric ID, not derivable
  from name/DOB/last4 like every other HDFC statement type. Confirmed by
  asking the user directly after the standard candidate list failed. Stored
  via the per-holding password override (`statement_secrets`), checked first
  by `candidate_passwords()`.
- Axis's password is the *same* name+DOB scheme already used for Axis CC
  statements — no new password logic needed, just the resolver/parser gaps.
- Each PDF's transaction section is bounded: HDFC starts at "Savings Account
  Details" and ends at "SUMMARY"; Axis starts at "Statement for account no."
  and ends at "Closing Balance" (before the Deposits/Credit Cards sections
  that follow in the same combined PDF). Page-footer lines ("Page 3 of 7")
  are filtered out so they don't get appended as narration noise.

### IDBI savings quirks
- Password = the 8-digit **Customer ID (CIF)** — not derivable from
  name/DOB/last4. `statement_password.candidate_passwords(..., extras=...)`
  receives it from `email_ingest._statement_extra_passwords`: holding metadata
  (`customer_id` / `cif`), labelled ids in the email body/subject
  ("Customer ID: …", "CIF No. …") and unlabelled 8-digit tokens (IDBI email
  bodies often state the Customer ID). On a successful unlock it is persisted
  as that holding's password override so later statements unlock even when the
  email omits it. If nothing matches, the Activity error tells the user to set
  the Customer ID as the statement password override (Settings → Statement
  Unlock) instead of the raw "No parser matched".
- Email attachments follow `I_<DDMMYYYY>_<branch>_<seq>_<last6>.PDF`; the
  trailing 6-digit token supplies last4 (IDBI senders only), so a person with
  multiple IDBI savings accounts resolves to the right one.
- Detector accepts both the current "Statement of Transaction …" wording and
  variant layouts exposing the Date/Particulars/Withdrawals/Deposits/Balance
  table; transaction dates accept `DD-MM-YYYY` and `DD/MM/YYYY`.

### HDFC PPF quirks
- Same 7-column "Statement of account" table layout as `hdfc_savings_txt.py`'s
  format (Date \| Narration \| Chq./Ref.No. \| Value Dt \| Withdrawal Amt. \|
  Deposit Amt. \| Closing Balance) — only the `Product : 1030 - PUBLIC
  PROVIDENT FUND` header line tells it apart from a regular savings PDF.
  Detected by `pdfplumber.extract_text()` after stripping all whitespace —
  this particular PDF's text extraction collapses spaces between words
  (`"HDFC BANK"` → `"hdfcbank"`), so both the marker strings and the
  account-number regex match against a space-stripped haystack.
- **Not a transaction-ledger parser.** A PPF deposit shown here ("NB
  Subscription...") is a transfer from the linked savings account, already
  recorded as a transaction there — feeding it into `transactions` again would
  double-count. Instead this is a holdings-snapshot parser like
  `cams_cas_pdf.py`: every row's Closing Balance becomes a `holding_valuations`
  point (`sync/ppf_statement_sync.py`), matched to the `ppf` holding by
  `metadata.account_number` (auto-creates the holding if none matches yet, same
  create-or-update pattern as CAMS). A multi-row statement backfills the whole
  balance history in one upload.
- Web: third upload mode on `/upload` ("PPF Statement", alongside "Bank
  Statement" / "CAMS"), `POST /v1/sync/ppf-statement` (multipart, optional
  password form field — this format usually isn't password-protected, unlike
  CC PDFs and CAMS CAS).

### CC PDF password derivation
CC statement PDFs are unlocked via `api/services/statement_password.py::candidate_passwords(bank, person_name, dob, last4, override)`.
Personal data lives in `api/models/statement_secrets.py` (encrypted) — DOB and per-holding name/password overrides.
The vault is populated via `PUT /v1/statement-secrets/dob` and `PUT /v1/statement-secrets/holdings/{id}` (Settings UI).

### CC statement summary → bills
Every CC parser (PDF, CSV, or XLSX) implements `statement_summary(file) -> StatementSummary | None`.
`api/services/statement_ingest.py::_run_ingest()` calls this after parsing and writes a `bills` row
(`kind=cc_statement`, `biller=parser.bank_name`) via `api/repos/bills.upsert_bill()`.
`BaseParser.statement_summary()` defaults to `None` — a CC parser that forgets to override it still
parses transactions fine but **silently creates zero bill reminders**, with no error anywhere (hit in
prod 2026-07-22: `hdfc_cc_csv.py` and `axis_cc_xlsx.py` both had `statement_balance()` but not
`statement_summary()`). `statement_balance()` should delegate to `statement_summary()` (see
`hdfc_cc_pdf.py`/`hdfc_cc_csv.py`/`axis_cc_xlsx.py`) rather than duplicating the extraction, so the
two can't drift.

### Checklist: adding a new CC PDF parser
In addition to the general checklist below, also:
- [ ] Implement `statement_summary(self, file) -> StatementSummary | None` (total_due, min_due, due_date, statement_period, last4)
- [ ] Implement `statement_balance(self, file)` — can delegate to `statement_summary`
- [ ] Set `bank_name = "Bank Name"` class attribute (used as bill `biller`)
- [ ] Add password scheme to `api/services/statement_password.py::candidate_passwords()`
- [ ] Add sender to `_POLL_QUERY` in `email_ingest.py`
- [ ] Golden-file tests should also assert `statement_summary` fields

---

## Checklist: adding a new statement parser

### 1 — Explore the file format
- [ ] Obtain 1-2 real statement files; put them in `data/<bank>/`
- [ ] Inspect structure: `pdfplumber` table extraction for PDFs, `pandas` for CSV/XLSX
- [ ] Note: date format, column order, debit/credit convention, balance column, any header/footer rows to skip
- [ ] Note: is it password-protected? What is the password scheme?

### 2 — Extend `parsers/reference.py` if needed
- [ ] Check whether existing patterns (`UPI/P2[MAP]/`, `UPI/[DC]R/`, `NEFT[/ ]`, `IMPS`, etc.) already extract the ref from this bank's description format
- [ ] If not, add a new pattern (strongest first, comment the bank/format it targets)
- [ ] For PDFs: descriptions may have intra-token newlines from column wrapping — pass `description_raw.replace("\n", "")` to the extractor so refs aren't split

### 3 — Create `parsers/<bank>_<type>.py`
- [ ] Extend `BaseParser` (`parsers/base.py`)
- [ ] Implement `detect(cls, file, *, password=None) -> bool`
  - Check file extension first (cheap gate)
  - Then check file content for bank-specific markers (no false positives)
  - If password-protected: use `password or <derived_fallback>`
- [ ] Implement `parse(self, file) -> list[ParsedTxn]`
  - Use `self._password` for encrypted files (set via constructor from `find_parser`)
  - Yield `ParsedTxn(txn_date, amount, description_raw, balance, reference)`
  - `description_raw` — verbatim, never clean or truncate
  - `amount` — negative for debits, positive for credits
  - `reference` — always via `extract_reference_value(...)`, never inline
- [ ] Optionally implement `statement_balance(self, file)` if the statement carries a total balance (CC due, FD value, etc.)

### 4 — Register the parser in all three places
- [ ] `api/services/parser_registry.py` — add to `PARSERS` list (used by web upload)
- [ ] `parsers/worker.py` — add to `_PARSERS` list (used by Redis queue / automated ingestion)
- [ ] `scripts/ingest_statement.py` — add to `_PARSERS` list (used by manual CLI ingestion)

### 5 — Update the upload page
- [ ] `web/app/upload/page.tsx` → add a row to `SUPPORTED_FORMATS` with bank, type, format, and how-to-get-it note

### 6 — Write tests in `tests/parsers/test_<bank>_<type>.py`
- [ ] Unit tests for helpers: `_parse_date`, `_parse_amount`, `_parse_row` — test edge cases with plain Python dicts/lists, no file I/O
- [ ] Unit tests for `detect()`: true positive, false for wrong extension, false for wrong content
- [ ] Golden-file test: `@pytest.mark.skipif(not FIXTURE.exists(), ...)` pointing to real file in `data/<bank>/`
  - Assert transaction count matches statement summary
  - Assert first transaction date/amount/reference
  - Assert no zero-amount rows leaked through

### 7 — Update this doc
- [ ] Add a row to the **Supported statement formats** table above
- [ ] Note any quirks (password scheme, date format oddities, split tokens, etc.)

---

## Reference extractor (`parsers/reference.py`)
`extract_reference_value(text)` → normalized ref string or None.
Handles: UPI RRN (12-digit), IMPS, NEFT/UTR, ACH, NACH UMRN, RD.
Normalization: uppercase, alphanumeric only (strips punctuation/spaces).
Used by both `upsert_transactions` (statement) and `ingest.py` (SMS) — always go through here.

## Statement ingestion flow
Upload → `parser_registry.dispatch()` → parser → rows pushed to Redis queue
→ APScheduler polls every 30s → `process_queue()` → `upsert_transactions()` → `match_or_insert()` per row
→ `apply_rules()` runs on all new transactions

### UCO Bank quirks
- Single-column PDF text flow; no separate debit/credit columns.
- Each transaction's description wraps across lines before AND after the date line.
- Sign is derived from the balance delta (not a separate column).
- Reference codes like `PFMSTRTR`, `MPAYTRTR`, `MPAYIMPSITRTR` are UCO-specific and not yet extracted by `reference.py` — add patterns there when SMS matching is needed.
- Detected by presence of `ucba0` (UCO IFSC code prefix) in page 1 text.

## Adding a new SMS bank
Add `_parse_<bank>()` in `parsers/sms_parser.py`, register in `parse_sms()`.
Test against real SMS samples in `data/sms-ref-data/sms-log-n8n.csv`.
Axios fallback (`data/sms-ref-data/rules.json`) catches any gaps automatically.
