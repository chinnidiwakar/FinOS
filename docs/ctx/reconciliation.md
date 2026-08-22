# Bank reconciliation context

## What "reconciliation" means here
Checking that FinOS's tracked income/spend for a person, over a date range,
actually explains the real change in their bank balances over that same
range — i.e. "where did every rupee in and out actually go." This is
distinct from `/spend` (which only shows categorized spend, already net of
exclusions) and from the Dashboard's net worth (a point-in-time snapshot,
not a flow reconciliation).

## The bridge formula
```
Actual Δcash(account)  = real closing balance − real opening balance   (from an actual statement)
Net Savings            = Income − Spend                                (existing EXCLUDED_FROM_SPEND filter)
Expected Δcash         = Net Savings − Investment outflow − CC-payment bank-side outflow
Residual               = Actual − Expected     → should be ≈0; a large residual is a real gap
```

Key gotchas, learned the hard way (see "Gaps found" below):
- **CC-payment bank-side debits are real cash leaving the bank** even though
  `cc_payment` is correctly excluded from "spend" (the purchase was already
  counted as spend when it happened on the card). When reconciling against
  real balances, you must subtract the bank-side debit leg of `cc_payment`
  separately — only the debit leg (`amount<0`, on an `ACCOUNT_TYPES`
  holding), never the card-side positive acknowledgment leg.
- **`txn_type='transfer'` only nets to zero if BOTH legs are tracked.** A
  transfer to an account FinOS doesn't track (or hasn't ingested) reduces
  real cash with no offsetting credit anywhere in the data — looks like a
  residual, but it's actually a missing account/ingestion gap, not free
  money.
- **A holding with zero transactions is invisible everywhere**, including in
  Net Savings — it won't show as a bug, just as a quietly wrong total.
  Always check `count(*)` per holding before trusting a reconciliation.

## Gaps found (2026-06-29 reconciliation session)

| Gap | Root cause | Fix | Status |
|---|---|---|---|
| ₹66,000 (10 txns, Canara/ICICI) hidden as fake self-transfer | Blanket `category_rules` row `"Bank Account XXX" → Transfer` (no recipient-name check) matched any masked UPI recipient | Rule deactivated; affected txns recategorized (`Other`, `txn_type=standard`) | ✅ Fixed |
| ₹1,00,000 (SONUS/OJANAKSINGH) hidden as fake self-transfer | Same defect, different rule: `IMPS.*HDFCBANK` (regex, no name check) | Rule deactivated; txn recategorized (`Lending`, `txn_type=standard`) | ✅ Fixed |
| Kotak account had **zero transactions ever** in FinOS | Statement emails always landed `skipped`/`unresolved` — never diagnosed because nothing else pointed at it | Manually ingested the real FY25-26 statement (195 txns) via `match_or_insert` + `upsert_holding_valuation` | ✅ Fixed (this once — automated pipeline now relies on the parser fix below for *future* statements) |
| `KotakSavingsPDFParser` only parsed page 1 of a multi-page statement (11 of 195 real rows) | Used `page.extract_table()`, whose grid detector finds a table on page 1 only | Rewritten to a line-anchored `extract_text()` approach (same style as `hdfc_combined_statement_pdf.py` / `axis_relationship_statement_pdf.py`), inferring DR/CR from the running-balance delta since the PDF text has no separate debit/credit column | ✅ Fixed |
| IndMoney US-stock funding source not found anywhere in Axis transactions | Unknown — exhaustively searched for "IndMoney", "Federal", "LRS", "remit", "Vested", "Stockal", `ACH-DR-*` merchants — nothing matched | Parked: assumed funded **before** FY25-26 (no evidence of an in-FY funding transaction) | ⚠️ Open — revisit if evidence surfaces |
| Two duplicate-looking ₹1,00,000 "UPI-XXXXXXXXXX0051" rows, dated 2026-05-20 | Found incidentally checking the `UPI-XXXXXXXXXX` rule; outside FY25-26 scope | Not investigated | ⚠️ Open — possible dedup issue, low priority |

## FY2025-26 reconciliation result (reference)
Income ₹48,13,383 · Spend ₹20,26,379 (after fixes above) · Net savings
₹26,41,899 (after including Kotak's real, previously-invisible activity) ·
Investment outflow ₹14,47,283 · CC-payment bank-side outflow ₹7,58,951 ·
Actual Δcash (HDFC+Axis+Kotak, from real statements) ₹7,01,029 · **Residual
₹2,65,365** (~10%, attributed to the open IndMoney item above).

## See also
The `/reconciliation` page (`web/app/reconciliation/page.tsx`, API
`api/routes/v1/reconciliation.py`) automates this bridge for any date range,
including a `suspicious_transfers` check — `txn_type='transfer'` rows with no
matching opposite-signed transaction on any of the person's other holdings —
which is the automated version of the manual cross-referencing that found
the two mis-categorized transactions above. Per-account `data_quality` flags
("verified"/"stale"/"missing") tell you which accounts need a fresh
statement uploaded before trusting the result.
