"""
Bank SMS parser — extracts transaction data from raw bank SMS text.

Input : raw SMS text + sender ID + received_at timestamp
Output: ParsedSMS dataclass, or None if the SMS is not a transaction alert.

Supported banks (from actual SMS samples):
  HDFC  (sender contains HDFCBK) — CC card 3410, savings account 2087
  Axis  (sender contains AXISBK) — CC cards 5184/5110/1689, savings 0129
  Kotak (sender contains KOTAKB) — savings account 3703
  ICICI (sender contains ICICIBK) — savings + CC
  IDBI  (sender contains IDBIBK) — savings account (NN-prefixed 5-digit mask);
        salary/Net Banking credits carry no year in "as of 03 DEC 18:49 hrs."

Supported wallets (from actual SMS samples, account_kind="wallet"):
  Pluxee     (sender contains PLUXEE) — meal wallet credit + card-spend debit
  Amazon Pay (sender contains JUSPAY) — wallet-balance spend only, via Juspay gateway
  Airtel     (sender contains AIRBNK) — wallet bill-payment spend only

Dedup key strategy:
  - UPI / NEFT / IMPS ref present → txn_ref = that reference number
  - Card swipe (no ref)           → txn_ref = None, fall back to (account, date, amount)
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path

from parsers.base import BalanceSnapshot, StatementSummary
from parsers.reference import extract_reference_value

# Import lazily to avoid circular imports when used outside the API
try:
    from api.models.transactions import TxnType
except ImportError:
    from enum import Enum
    class TxnType(str, Enum):  # type: ignore[no-redef]
        standard    = "standard"
        transfer    = "transfer"
        cc_payment  = "cc_payment"
        investment  = "investment"


@dataclass
class ParsedSMS:
    amount:       Decimal
    txn_type:     TxnType
    direction:    str           # "debit" | "credit"
    txn_date:     date
    account_last4: str          # last 4 digits of card or account number
    account_kind: str           # "cc" | "savings" | "wallet"
    bank:         str | None    # "hdfc" | "axis" | "icici" | ... (None = unknown)
    merchant:     str | None    # VPA, merchant name, or beneficiary
    txn_ref:      str | None    # UPI / NEFT / IMPS reference — primary dedup key
    description_raw: str        # original raw SMS (stored verbatim)
    available_balance: Decimal | None = None  # post-txn balance from savings SMS (never set for CC)
    # Foreign-currency card swipe: the original value. amount is then 0 (unless
    # the alert itself carried an INR figure), and the statement settles the INR.
    fx_currency: str | None = None
    fx_amount: Decimal | None = None
    # Optional post-payment CC bill hints carried by some payment-received SMS
    # (YES BANK). Used only to identify the card when the SMS omits its last4.
    cc_total_due: Decimal | None = None
    cc_min_due: Decimal | None = None
    cc_due_date: date | None = None


def parse_sms(raw: str, sender: str, received_at: datetime) -> ParsedSMS | None:
    """
    Parse a bank transaction SMS.
    Returns ParsedSMS on success, None if not a financial transaction.

    Strategy:
      1. Hand-written parser — covers known patterns, extracts txn_ref reliably.
      2. Axios rules fallback — 240+ production-tested patterns from rules.json,
         catches edge cases the hand-written parser misses.
    """
    s = sender.lower()
    if "hdfcbk" in s:
        result = _parse_hdfc(raw, received_at)
    elif "axisbk" in s:
        result = _parse_axis(raw, received_at)
    elif "kotakb" in s:
        result = _parse_kotak(raw, received_at)
    elif "icicibk" in s or "icici" in s:
        result = _parse_icici(raw, received_at)
    elif "idbi" in s:
        result = _parse_idbi(raw, received_at)
    elif "pluxee" in s:
        result = _parse_pluxee(raw, received_at)
    elif "juspay" in s:
        result = _parse_amazonpay_balance(raw, received_at)
    elif "airbnk" in s:
        result = _parse_airtel_wallet(raw, received_at)
    elif "yesbnk" in s or "yesbk" in s or "yesbank" in s:
        result = _parse_yes(raw, received_at)
    elif "onecrd" in s or "fedbnk" in s or "fedone" in s:
        result = _parse_federal_onecard(raw, received_at)
    else:
        result = None

    if result is None and "yes bank" in raw.lower():
        result = _parse_yes(raw, received_at)
    if result is None and "federal bank" in raw.lower() and "one credit card" in raw.lower():
        result = _parse_federal_onecard(raw, received_at)
    if result is None and "idbi bank" in raw.lower():
        result = _parse_idbi(raw, received_at)

    return (
        result
        or _axios_fallback(raw, sender, received_at)
        or _parse_generic(raw, sender, received_at)
    )


# ── Shared helpers ────────────────────────────────────────────────────────────

_MONTH_ABB = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}


def _amt(s: str) -> Decimal | None:
    try:
        return Decimal(s.replace(",", "").strip())
    except InvalidOperation:
        return None


def _date(s: str, received_at: datetime) -> date:
    """Parse several Indian bank date formats into a date object."""
    s = s.strip()
    # YYYY-MM-DD
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return date(int(m[1]), int(m[2]), int(m[3]))
    # D-M-YYYY or DD-MM-YYYY
    m = re.match(r"(\d{1,2})-(\d{1,2})-(\d{4})", s)
    if m:
        return date(int(m[3]), int(m[2]), int(m[1]))
    # DD-MMM-YYYY e.g. 27-DEC-2026 — must come BEFORE the 2-digit-year branch,
    # otherwise re.match swallows "20" out of the year and returns 2020.
    m = re.match(r"(\d{1,2})-([A-Z]{3})-(\d{4})\b", s.upper())
    if m and m[2] in _MONTH_ABB:
        return date(int(m[3]), _MONTH_ABB[m[2]], int(m[1]))
    # DD-MMM-YY e.g. 28-MAY-25
    m = re.match(r"(\d{1,2})-([A-Z]{3})-(\d{2})\b", s.upper())
    if m and m[2] in _MONTH_ABB:
        return date(2000 + int(m[3]), _MONTH_ABB[m[2]], int(m[1]))
    # "27 Dec 2026" / "27 Dec, 2026" / "Dec 27, 2026"
    m = re.match(r"(\d{1,2})[\s-]+([A-Za-z]{3}),?[\s-]+(\d{4})\b", s)
    if m and m[2].upper() in _MONTH_ABB:
        return date(int(m[3]), _MONTH_ABB[m[2].upper()], int(m[1]))
    m = re.match(r"([A-Za-z]{3})\s+(\d{1,2}),?\s+(\d{4})\b", s)
    if m and m[1].upper() in _MONTH_ABB:
        return date(int(m[3]), _MONTH_ABB[m[1].upper()], int(m[2]))
    # DD-MM-YY or DD/MM/YY e.g. 03-06-25 or 10/12/26
    m = re.match(r"(\d{2})[-/](\d{2})[-/](\d{2})$", s)
    if m:
        return date(2000 + int(m[3]), int(m[2]), int(m[1]))
    # DD-MM (no year) — infer year from received_at
    m = re.match(r"(\d{2})-(\d{2})$", s)
    if m:
        day, month = int(m[1]), int(m[2])
        year = received_at.year
        if month > received_at.month:
            year -= 1
        return date(year, month, day)
    # "Dow Mon DD YYYY ..." e.g. "Fri Aug 07 2026 23:14:29" (Pluxee credit SMS)
    m = re.match(r"[A-Za-z]{3}\s+([A-Za-z]{3})\s+(\d{1,2})\s+(\d{4})", s)
    if m and m[1].upper() in _MONTH_ABB:
        return date(int(m[3]), _MONTH_ABB[m[1].upper()], int(m[2]))
    return received_at.date()


def _classify(merchant: str | None, narration: str) -> TxnType:
    """Assign txn_type from merchant/narration keywords."""
    text = f"{merchant or ''} {narration}".lower()
    if any(k in text for k in ["groww", "nach", "ach-dr", "sip", "invest", "mutual fund", "indmoney", "gullak", "zerodha"]):
        return TxnType.investment
    if any(k in text for k in ["cred club", "credit card payment", "cc payment"]):
        return TxnType.cc_payment
    if any(k in text for k in ["upi lite", "upilite", "atm wdl", "cash wdl", "atm withdrawal", "cash withdrawal"]):
        return TxnType.transfer
    return TxnType.standard


def _normalize(raw: str) -> str:
    """Collapse all whitespace to single spaces for easier regex matching."""
    return " ".join(raw.split())


def _extract_savings_balance(text: str) -> Decimal | None:
    """
    Extract the post-transaction available balance from a savings SMS.
    Matches patterns seen across HDFC, Axis, and Kotak:
      Avl Bal: INR 5,83,149.17   (Axis)
      Avl Bal INR 45,000.00      (HDFC)
      Avail Bal Rs 45,230.10     (Kotak)
      Available Balance: INR ... (generic)
    Only called for savings-account patterns — never for CC alerts.
    """
    m = re.search(
        r"(?:avl|avail(?:able)?)\s*\.?\s*bal(?:ance)?[:\s]+(?:INR|Rs\.?)\s*([\d,]+(?:\.\d+)?)",
        text, re.I,
    )
    return _amt(m[1]) if m else None


# ── Axis Bank ref/merchant extractor ─────────────────────────────────────────

def _axis_ref_merchant(narration: str) -> tuple[str | None, str | None]:
    """
    Parse Axis Bank narration strings like:
      UPI/P2M/515430746283/Amazon Pay Credit C
      NEFT/MB/AXOMB40002200544/beneficiary
      IMPS/P2A/515116906555/Meen
      ACH-DR-Groww-00001SWVKX5JP
      RD/925050058613538/ARUN SH
    Returns (txn_ref, merchant).
    """
    # UPI: UPI/P2M/{12-digit ref}/{merchant}
    m = re.search(r"UPI/P2[MAP]/(\d+)/(.+?)(?:\s*$|/)", narration, re.I)
    if m:
        return m[1], m[2].strip() or None

    # NEFT: NEFT/{prefix}/{ref}/{merchant} or NEFT/{ref}/{merchant}
    m = re.search(r"NEFT/(?:[A-Z]+/)?([A-Z0-9]+)/(.+?)(?:\s*$)", narration, re.I)
    if m:
        return m[1], m[2].strip() or None

    # IMPS: IMPS/P2A/{ref}/{merchant}
    m = re.search(r"IMPS/P2[MAP]/(\d+)/(.+?)(?:\s*$)", narration, re.I)
    if m:
        return m[1], m[2].strip() or None

    # ACH: ACH-DR-{merchant}-{ref}  or  ACH-CR-{source}-{ref}
    m = re.search(r"ACH-(?:DR|CR)-([^-\s]+)-(\S+)", narration, re.I)
    if m:
        return m[2], m[1].strip() or None

    # RD (Recurring Deposit): RD/{ref}/{name}
    m = re.search(r"RD/(\w+)/(.+?)(?:\s*$)", narration, re.I)
    if m:
        return m[1], m[2].strip() or None

    return None, narration.strip() or None


# ── HDFC Bank ─────────────────────────────────────────────────────────────────

def _parse_hdfc(raw: str, received_at: datetime) -> ParsedSMS | None:
    t = _normalize(raw)

    # 1. CC UPI debit — "Txn Rs.{amt} On HDFC Bank Card {last4} At {vpa} by UPI {ref} On {DD-MM}"
    #    Covers both single-line and multi-line (normalized).
    m = re.search(
        r"Txn Rs\.([\d,]+(?:\.\d+)?)\s+On HDFC Bank Card\s+(\d{4})\s+At\s+(.+?)\s+by UPI\s+(\d+)\s+On\s+(\d{2}-\d{2})",
        t, re.I,
    )
    if m:
        a = _amt(m[1])
        return a and ParsedSMS(
            amount=a, txn_type=TxnType.standard, direction="debit",
            txn_date=_date(m[5], received_at),
            account_last4=m[2], account_kind="cc", bank="hdfc",
            merchant=m[3].strip(), txn_ref=m[4], description_raw=raw,
        )

    # 2. CC physical swipe — "Spent Rs.{amt} On HDFC Bank Card {last4} At {merchant} On {YYYY-MM-DD}:..."
    m = re.search(
        r"Spent Rs\.([\d,]+(?:\.\d+)?)\s+On HDFC Bank Card\s+(\d{4})\s+At\s+(.+?)\s+On\s+(\d{4}-\d{2}-\d{2})",
        t, re.I,
    )
    if m:
        a = _amt(m[1])
        return a and ParsedSMS(
            amount=a, txn_type=TxnType.standard, direction="debit",
            txn_date=_date(m[4], received_at),
            account_last4=m[2], account_kind="cc", bank="hdfc",
            merchant=m[3].strip(), txn_ref=None, description_raw=raw,
        )

    # 3. CC payment received, with ref — "HDFC Bank Cardmember, Online Payment of Rs.{amt}
    #    vide Ref# {ref} was credited to your card ending {last4} On {DD/MMM/YYYY}..."
    #    This is the authoritative bank acknowledgment of a payment landing on the card —
    #    parse it as cc_payment on the card holding itself, not the originating account.
    #    Needed for payments routed through a third-party app (e.g. Cred): there is no
    #    "savings-account debit" SMS in that case, since the bank never sees the source
    #    account — this ack (or the CC statement, eventually) is the only signal at all.
    m = re.search(
        r"Online Payment of Rs\.?\s*([\d,]+(?:\.\d+)?)\s+vide Ref#\s*([A-Za-z0-9]+)\s+"
        r"was credited to your card ending\s+(\d{4})\s+On\s+(\d{2})/([A-Z]{3})/(\d{4})",
        t, re.I,
    )
    if m:
        a = _amt(m[1])
        month = _MONTH_ABB.get(m[5].upper())
        if a and month:
            return ParsedSMS(
                amount=a, txn_type=TxnType.cc_payment, direction="credit",
                txn_date=date(int(m[6]), month, int(m[4])),
                account_last4=m[3], account_kind="cc", bank="hdfc",
                merchant=None, txn_ref=m[2], description_raw=raw,
            )

    # 4. CC payment acknowledgment (no ref) — "PAYMENT OF Rs. {amt} RECEIVED TOWARDS YOUR
    #    CREDIT CARD ENDING WITH {last4} ON {date}.YOUR AVAILABLE LIMIT IS..."
    # Skip: HDFC sends this as a second, redundant confirmation of the same payment
    # alongside pattern 3's Ref#-bearing message — without a ref this one can't dedup
    # against it, so storing it would double-count. If pattern 3 stops covering some
    # variant, this becomes the only signal and would need its own parse.
    if re.search(r"RECEIVED TOWARDS YOUR CREDIT CARD", t, re.I):
        return None

    # 5. Savings NEFT/IMPS credit — "INR {amt} deposited in HDFC Bank A/c XX{last4} on {date} for {narration}"
    m = re.search(
        r"INR\s+([\d,]+(?:\.\d+)?)\s+deposited in HDFC Bank A/c XX(\d{4})\s+on\s+(\S+)\s+for\s+(.+?)(?:\.Avl|$)",
        t, re.I,
    )
    if m:
        a = _amt(m[1])
        if not a:
            return None
        narration = m[4].strip()
        # Extract UTR if present e.g. UTIBN62025052831267474
        ref_m = re.search(r"UTR[N]?([A-Z0-9]+)", narration, re.I)
        txn_ref = ref_m.group(0) if ref_m else None
        return ParsedSMS(
            amount=a, txn_type=TxnType.standard, direction="credit",
            txn_date=_date(m[3], received_at),
            account_last4=m[2], account_kind="savings", bank="hdfc",
            merchant=None, txn_ref=txn_ref, description_raw=raw,
            available_balance=_extract_savings_balance(t),
        )

    # 6. Savings UPI debit —
    #    "Sent Rs.5000.00\nFrom HDFC Bank A/C *6816\nTo NSE ZERODHA COINS\nOn 10/12/26\nRef 104677989715\nNot You?..."
    m = re.search(
        r"Sent Rs\.?\s*([\d,]+(?:\.\d+)?)\s+From HDFC Bank A/C\s*\*?(\d{4})\s+To\s+(.+?)\s+On\s+(\d{2}/\d{2}/\d{2,4})\s+Ref\s+(\d+)",
        t, re.I,
    )
    if m:
        a = _amt(m[1])
        if not a:
            return None
        merchant = m[3].strip()
        return ParsedSMS(
            amount=a,
            txn_type=_classify(merchant, t),
            direction="debit",
            txn_date=_date(m[4], received_at),
            account_last4=m[2],
            account_kind="savings",
            bank="hdfc",
            merchant=merchant,
            txn_ref=m[5],
            description_raw=raw,
        )

    return None


# ── Axis Bank ─────────────────────────────────────────────────────────────────

def _parse_axis(raw: str, received_at: datetime) -> ParsedSMS | None:
    t = _normalize(raw)

    # 1. CC card swipe — "Card no. XX{last4} INR {amt} {DD-MM-YY} {HH:MM:SS} {merchant} Avl Lmt..."
    m = re.search(
        r"Card no\. XX(\d{4})\s+INR\s+([\d,]+(?:\.\d+)?)\s+(\d{2}-\d{2}-\d{2})\s+\d{2}:\d{2}:\d{2}\s+(.+?)\s+Avl Lmt",
        t, re.I,
    )
    if m:
        a = _amt(m[2])
        return a and ParsedSMS(
            amount=a, txn_type=TxnType.standard, direction="debit",
            txn_date=_date(m[3], received_at),
            account_last4=m[1], account_kind="cc", bank="axis",
            merchant=m[4].strip(), txn_ref=None, description_raw=raw,
        )

    # 1b. CC card swipe (alternate wording) — "Spent INR {amt} Axis Bank Card no.
    #     XX{last4} {DD-MM-YY} {HH:MM:SS} IST {merchant} Avl Limit: INR {limit}
    #     Not you? SMS BLOCK {last4} to {number}"
    m = re.search(
        r"Spent INR\s+([\d,]+(?:\.\d+)?)\s+Axis Bank Card no\. XX(\d{4})\s+"
        r"(\d{2}-\d{2}-\d{2})\s+\d{2}:\d{2}:\d{2}\s+IST\s+(.+?)\s+Avl Limit",
        t, re.I,
    )
    if m:
        a = _amt(m[1])
        return a and ParsedSMS(
            amount=a, txn_type=TxnType.standard, direction="debit",
            txn_date=_date(m[3], received_at),
            account_last4=m[2], account_kind="cc", bank="axis",
            merchant=m[4].strip(), txn_ref=None, description_raw=raw,
        )

    # 2. CC payment received — "Payment of INR {amt} has been received towards your Axis
    #    Bank Credit Card [no.] XX{last4} [on {date}]."
    #    Parsed as cc_payment on the card holding — needed for payments routed through a
    #    third-party app (e.g. Cred), where there's no originating-account debit SMS at
    #    all for this system to see; this bank ack is the only signal.
    #    NOTE: built from a remembered phrase + the Axios rules.json hint for this bank,
    #    not a verified real sample — re-check against an actual message if it doesn't match.
    m = re.search(
        r"Payment of (?:INR|Rs\.?)\s*([\d,]+(?:\.\d+)?)\s+has been received towards your "
        r"Axis Bank Credit Card\s*(?:no\.?|number)?\s*[Xx]*(\d{4})(?:\s+on\s+(\S+))?",
        t, re.I,
    )
    if m:
        a = _amt(m[1])
        if a:
            return ParsedSMS(
                amount=a, txn_type=TxnType.cc_payment, direction="credit",
                txn_date=_date(m[3], received_at) if m[3] else received_at.date(),
                account_last4=m[2], account_kind="cc", bank="axis",
                merchant=None, txn_ref=None, description_raw=raw,
            )

    # 3. Savings debited (inline) — "INR {amt} debited A/c no. XX{last4} {DD-MM-YY}, {time} {narration} Not you?"
    m = re.search(
        r"INR\s+([\d,]+(?:\.\d+)?)\s+debited\s+A/c no\. XX(\d{4})\s+(\d{2}-\d{2}-\d{2}),?\s+[\d:]+\s*(?:IST\s+)?(.+?)(?:\s+Not you|\s*$)",
        t, re.I,
    )
    if m:
        a = _amt(m[1])
        if not a:
            return None
        narration = m[4].strip().rstrip("-").strip()
        txn_ref, merchant = _axis_ref_merchant(narration)
        return ParsedSMS(
            amount=a, txn_type=_classify(merchant, narration), direction="debit",
            txn_date=_date(m[3], received_at),
            account_last4=m[2], account_kind="savings", bank="axis",
            merchant=merchant, txn_ref=txn_ref, description_raw=raw,
            available_balance=_extract_savings_balance(t),
        )

    # 4. Savings debited (multiline/Debit prefix) — "Debit INR {amt} Axis Bank A/c XX{last4} {DD-MM-YY} {time} {narration} WhatsApp BAL..."
    m = re.search(
        r"Debit INR\s+([\d,]+(?:\.\d+)?)\s+Axis Bank A/c XX(\d{4})\s+(\d{2}-\d{2}-\d{2})\s+[\d:]+\s+(.+?)(?:\s+WhatsApp BAL|\s+Not You|\s*$)",
        t, re.I,
    )
    if m:
        a = _amt(m[1])
        if not a:
            return None
        narration = m[4].strip()
        txn_ref, merchant = _axis_ref_merchant(narration)
        return ParsedSMS(
            amount=a, txn_type=_classify(merchant, narration), direction="debit",
            txn_date=_date(m[3], received_at),
            account_last4=m[2], account_kind="savings", bank="axis",
            merchant=merchant, txn_ref=txn_ref, description_raw=raw,
            available_balance=_extract_savings_balance(t),
        )

    # 5. Savings credited (single-line Info format) — "INR {amt} credited to A/c no. XX{last4} on {date} at {time} IST. Info - {narration}."
    m = re.search(
        r"INR\s+([\d,]+(?:\.\d+)?)\s+credited to A/c no\. XX(\d{4})\s+on\s+(\d{2}-\d{2}-\d{2})\s+at\s+[\d:]+\s+IST\.\s+Info\s*-\s*(.+?)(?:\.\s*Chk Bal|\s*$)",
        t, re.I,
    )
    if m:
        a = _amt(m[1])
        if not a:
            return None
        narration = m[4].strip()
        txn_ref, merchant = _axis_ref_merchant(narration)
        return ParsedSMS(
            amount=a, txn_type=TxnType.standard, direction="credit",
            txn_date=_date(m[3], received_at),
            account_last4=m[2], account_kind="savings", bank="axis",
            merchant=merchant, txn_ref=txn_ref, description_raw=raw,
            available_balance=_extract_savings_balance(t),
        )

    # 6. Savings credited (multiline) — "INR {amt} credited A/c no. XX{last4} {date}, {time} {narration} - Axis Bank"
    m = re.search(
        r"INR\s+([\d,]+(?:\.\d+)?)\s+credited\s+A/c no\. XX(\d{4})\s+(\d{2}-\d{2}-\d{2}),?\s+[\d:]+\s*(?:IST\s+)?(.+?)\s*-\s*Axis Bank",
        t, re.I,
    )
    if m:
        a = _amt(m[1])
        if not a:
            return None
        narration = m[4].strip()
        txn_ref, merchant = _axis_ref_merchant(narration)
        return ParsedSMS(
            amount=a, txn_type=TxnType.standard, direction="credit",
            txn_date=_date(m[3], received_at),
            account_last4=m[2], account_kind="savings", bank="axis",
            merchant=merchant, txn_ref=txn_ref, description_raw=raw,
            available_balance=_extract_savings_balance(t),
        )

    # 7. Mandate/UPI debit (no account number) — "Your A/c has been debited towards {merchant}
    #    for INR {amt} on {DD-MM-YY}. {vpa} - Axis Bank"
    #    Sent for recurring mandates processed via UPI rails (e.g. Gullak Money, INDmoney).
    #    The VPA is the merchant's fixed UPI address, NOT unique per transaction (two same-day
    #    debits to the same merchant share the same VPA), so txn_ref=None and composite
    #    (account, date, amount) dedup applies. No account number appears in the SMS; account
    #    resolution uses institution="axis" in resolve_account to disambiguate.
    m = re.search(
        r"Your A/c has been debited towards (.+?) for INR ([\d,]+(?:\.\d+)?)\s+on\s+(\d{2}-\d{2}-\d{2})\.\s+\S+\s*-\s*Axis Bank",
        t, re.I,
    )
    if m:
        a = _amt(m[2])
        if a:
            merchant = m[1].strip()
            return ParsedSMS(
                amount=a, txn_type=_classify(merchant, t), direction="debit",
                txn_date=_date(m[3], received_at),
                account_last4="", account_kind="savings", bank="axis",
                merchant=merchant, txn_ref=None, description_raw=raw,
            )

    # 8. NACH debit confirmation — "NACH debit towards {merchant} for INR {amt} with UMRN {umrn} ... A/c no. XX{last4} today"
    # Skip: this is a redundant processing confirmation. The actual debit is already
    # captured by the per-transaction "Debit INR ... ACH-DR-{merchant}-{ref}" alert
    # (pattern #4), which carries a UNIQUE ref. The only identifier here is the UMRN —
    # a mandate id that repeats on every monthly auto-debit (see
    # parsers/reference.py::_NON_UNIQUE_REF_TYPES), so it cannot dedup against the alert
    # and, if stored as txn_ref, falsely collapses every month's SIP into one row.
    if re.search(r"NACH debit towards\s+.+?\s+with UMRN\s+\S+", t, re.I):
        return None

    # 9. Savings debited (alternate format, 4-digit year, narration before date) —
    #    "INR {amt} debited from A/c no. XX{digits} on {narration} {DD-MM-YYYY} {HH:MM:SS} IST"
    #    Account may be XX + 6 digits (XX390129); extract last 4.
    m = re.search(
        r"INR\s+([\d,]+(?:\.\d+)?)\s+debited\s+from\s+A/c no\. XX\d*(\d{4})\s+on\s+(.+?)\s+(\d{2}-\d{2}-\d{4})\s+\d{2}:\d{2}:\d{2}",
        t, re.I,
    )
    if m:
        a = _amt(m[1])
        if not a:
            return None
        narration = m[3].strip()
        txn_ref, merchant = _axis_ref_merchant(narration)
        return ParsedSMS(
            amount=a, txn_type=_classify(merchant, narration), direction="debit",
            txn_date=_date(m[4], received_at),
            account_last4=m[2], account_kind="savings", bank="axis",
            merchant=merchant, txn_ref=txn_ref, description_raw=raw,
            available_balance=_extract_savings_balance(t),
        )

    # 10. CC cashback credit —
    #     "Congratulations! INR 10 cashback has been credited to your Airtel Axis Bank Credit Card no. XX0763 for NOV'26 spends."
    m = re.search(
        r"INR\s+([\d,]+(?:\.\d+)?)\s+cashback\s+has\s+been\s+credited\s+to\s+your\s+.*?Credit\s+Card\s+no\.\s*XX(\d{4})\b",
        t, re.I,
    )
    if m:
        a = _amt(m[1])
        if not a:
            return None
        return ParsedSMS(
            amount=a, txn_type=TxnType.refund, direction="credit",
            txn_date=received_at.date(),
            account_last4=m[2], account_kind="cc", bank="axis",
            merchant="Axis Cashback", txn_ref=None, description_raw=raw,
        )

    return None


# ── ICICI Bank ────────────────────────────────────────────────────────────────

def _find_date_token(text: str) -> str | None:
    """First date-looking token in the message (DD-Mon-YY, DD-MM-YYYY, ...)."""
    m = re.search(
        r"\b(\d{1,2}[-/][A-Za-z]{3}[-/]\d{2,4}"
        r"|\d{1,2}[-/]\d{1,2}[-/]\d{2,4}"
        r"|\d{1,2}\s+[A-Za-z]{3},?\s+\d{4})\b",
        text,
    )
    if m:
        return m.group(1)
    m = re.search(r"\b([A-Za-z]{3}\s+\d{1,2},?\s+\d{4})\b", text)
    return m.group(1) if m else None


def _parse_icici(raw: str, received_at: datetime) -> ParsedSMS | None:
    t = _normalize(raw)

    def _txn_date() -> date:
        tok = _find_date_token(t)
        return _date(tok, received_at) if tok else received_at.date()

    # 1. Credit card spend —
    #    "ICICI Bank Credit Card XX1234 has been used for Rs. 1,234.56 at AMAZON on 24-Dec-26."
    #    "Transaction alert: INR 1,234.56 spent on your ICICI Bank Credit Card XX1234 at AMAZON..."
    #    "ICICI Bank Credit Card XX1234 debited with INR 1,234.56 on 24-DEC-26 at AMAZON."
    m_amt_first = re.search(
        r"(?:Rs\.?|INR)\s*([\d,]+(?:\.\d+)?)\s+(?:spent|used)\b.*?"
        r"ICICI\s+Bank\s+Credit\s+Card\s*(?:no\.?\s*)?(?:XX|X|\*)?\s*(\d{4})\b",
        t, re.I,
    )
    m_card_first = re.search(
        r"ICICI\s+Bank\s+Credit\s+Card\s*(?:no\.?\s*)?(?:XX|X|\*)?\s*(\d{4})\b"
        r".{0,90}?(?:has\s+been\s+used\s+for|used\s+for|debited\s+with|spent)\s*(?:of\s+)?"
        r"(?:Rs\.?|INR)\s*([\d,]+(?:\.\d+)?)",
        t, re.I,
    )
    if m_amt_first or m_card_first:
        if m_amt_first:
            a, last4 = _amt(m_amt_first.group(1)), m_amt_first.group(2)
        else:
            last4, a = m_card_first.group(1), _amt(m_card_first.group(2))
        if a:
            merchant = None
            mm = re.search(r"\b(?:at|@)\s+(.+?)(?:\s+on\s+\d|\s*\.|$)", t, re.I)
            if mm:
                merchant = mm.group(1).strip(" .")
            return ParsedSMS(
                amount=a, txn_type=_classify(merchant, t), direction="debit",
                txn_date=_txn_date(), account_last4=last4, account_kind="cc",
                bank="icici", merchant=merchant, txn_ref=extract_reference_value(t),
                description_raw=raw,
            )

    # 2. Savings debit / credit —
    #    "ICICI Bank: Rs 500.00 debited from your A/c XX1234 on 24-Dec-26. Info: UPI/... Avl Bal: Rs. ..."
    #    "ICICI Bank: Rs. 5,000.00 credited to your A/c XX1234 on 24-12-2026..."
    a_first = re.search(
        r"(?:Rs\.?|INR)\s*([\d,]+(?:\.\d+)?)\s*(?:has\s+been\s+|is\s+)?(debited|credited)\b"
        r"[^.]{0,60}?\bA/?c\s*(?:no\.?\s*)?(?:XX|X|\*)?\s*(\d{4})\b",
        t, re.I,
    )
    if a_first:
        a = _amt(a_first.group(1))
        direction = "credit" if a_first.group(2).lower() == "credited" else "debit"
        last4 = a_first.group(3)
        merchant = None
        mm = re.search(r"\b(?:to|at|@)\s+(.+?)(?:\s+on\s+\d|\s*\.|\s+UPI|\s+Ref|$)", t, re.I)
        if mm:
            merchant = mm.group(1).strip(" .")
        if a:
            return ParsedSMS(
                amount=a, txn_type=_classify(merchant, t), direction=direction,
                txn_date=_txn_date(), account_last4=last4, account_kind="savings",
                bank="icici", merchant=merchant, txn_ref=extract_reference_value(t),
                description_raw=raw, available_balance=_extract_savings_balance(t),
            )

    # 3. Account-first wording —
    #    "Your ICICI Bank Account XX1234 has been debited by Rs.500.00 on 24-Dec-2026..."
    acct_first = re.search(
        r"\b(?:A/?c|account)\s*(?:no\.?\s*)?(?:XX|X|\*)?\s*(\d{4})\b[^.]{0,30}?\bhas\s+been\s+"
        r"(debited|credited)\s*(?:with|by|for)?\s*(?:Rs\.?|INR)?\s*([\d,]+(?:\.\d+)?)",
        t, re.I,
    )
    if acct_first:
        last4 = acct_first.group(1)
        direction = "credit" if acct_first.group(2).lower() == "credited" else "debit"
        a = _amt(acct_first.group(3))
        if a:
            return ParsedSMS(
                amount=a, txn_type=_classify(None, t), direction=direction,
                txn_date=_txn_date(), account_last4=last4, account_kind="savings",
                bank="icici", merchant=None, txn_ref=extract_reference_value(t),
                description_raw=raw, available_balance=_extract_savings_balance(t),
            )

    return None


# ── IDBI Bank ─────────────────────────────────────────────────────────────────

# Real samples (sender VM-IDBIBK-S) — salary credits:
#   "IDBI Bank A/c NN26953 credited for INR 84800.00 through Net Banking.
#    Bal INR 84800.63 (incl. of chq in clg) as of 03 DEC 18:49 hrs."
#   "IDBI Bank A/c NN26953 credited for INR 84800.00 through Net Banking.
#    Bal INR 85068.63 (incl. of chq in clg) as of 02 JAN 13:57 hrs."
#
# Distinctive quirks handled here:
#   - The account mask is "NN" + 5 digits (not the usual "XX" + last 4) — the
#     trailing 4 digits are the last-4 used for account resolution.
#   - "as of 03 DEC 18:49 hrs." has no year — inferred from received_at, rolling
#     back a year when the month is ahead of the receipt month (e.g. a 31-DEC
#     alert received on 01-JAN).
#   - The post-transaction balance is "Bal INR ...", not "Avl/Available Bal".

# "through <channel>" values that describe the rail, not a counterparty.
_IDBI_CHANNELS = {
    "net banking", "internet banking", "mobile banking", "upi", "neft", "imps",
    "rtgs", "atm", "atm wdl", "cash", "cheque", "chq", "branch", "ecs", "nach",
    "standing instruction", "si", "auto sweep",
}


def _parse_idbi(raw: str, received_at: datetime) -> ParsedSMS | None:
    t = _normalize(raw)

    m = re.search(
        r"\bIDBI\s+Bank\s+A/?c\s+(?:no\.?\s*)?([A-Za-z*]{0,4}\d{2,})\s+"
        r"(credited|debited)\s+(?:for|with)\s+(?:INR|Rs\.?)\s*([\d,]+(?:\.\d+)?)",
        t, re.I,
    )
    if not m:
        return None

    acct_digits = re.sub(r"\D", "", m[1])
    if len(acct_digits) < 4:
        return None
    amount = _amt(m[3])
    if not amount or amount <= 0:
        return None

    direction = "credit" if m[2].lower() == "credited" else "debit"

    # Counterparty / narration after "through" — a bare channel name ("Net
    # Banking", "UPI", "NEFT", ...) is not a merchant, so leave it None.
    merchant = None
    nm = re.search(
        r"\bthrough\s+(.+?)(?:\.?\s*\b(?:Bal(?:ance)?|Available|as\s+of)\b|\s*\.\s*$|\s*$)",
        t, re.I,
    )
    if nm:
        narration = nm[1].strip(" .")
        if narration and narration.lower() not in _IDBI_CHANNELS:
            merchant = narration

    bal_m = re.search(
        r"\bBal(?:ance)?\s*(?:is|:)?\s*(?:INR|Rs\.?)\s*([\d,]+(?:\.\d+)?)",
        t, re.I,
    )
    available_balance = _amt(bal_m[1]) if bal_m else None

    txn_date = received_at.date()
    dm = re.search(r"\bas\s+of\s+(\d{1,2})\s+([A-Za-z]{3})(?:,?\s+(\d{4}))?\b", t, re.I)
    if dm and dm[2].upper() in _MONTH_ABB:
        day, month = int(dm[1]), _MONTH_ABB[dm[2].upper()]
        if dm[3]:
            year = int(dm[3])
        else:
            year = received_at.year
            if month > received_at.month:
                year -= 1
        try:
            txn_date = date(year, month, day)
        except ValueError:
            pass

    return ParsedSMS(
        amount=amount,
        txn_type=_classify(merchant, t),
        direction=direction,
        txn_date=txn_date,
        account_last4=acct_digits[-4:],
        account_kind="savings",
        bank="idbi",
        merchant=merchant,
        txn_ref=extract_reference_value(t),
        description_raw=raw,
        available_balance=available_balance,
    )


# ── CC statement-generated SMS (bill reminders, not transactions) ─────────────
# Separate from parse_sms()/ParsedSMS: these carry a billing summary (total/min
# due, due date), not a single transaction, so they feed StatementSummary →
# upsert_bill instead of match_or_insert. See api/routes/v1/ingest.py::ingest_sms.

def parse_statement_sms(raw: str, sender: str, received_at: datetime) -> StatementSummary | None:
    """
    Parse a CC statement-generated SMS into a StatementSummary for bill creation.
    Supports Axis Bank CC, ICICI Bank CC, and Federal Bank OneCard.
    """
    s = sender.lower()
    if "axisbk" in s:
        return _parse_axis_statement_sms(raw, received_at)
    if "icici" in s:
        return _parse_icici_statement_sms(raw, received_at)
    if "yesbnk" in s or "yesbk" in s or "yesbank" in s:
        return _parse_yes_statement_sms(raw, received_at)
    if "fedone" in s or "onecrd" in s or (
        "one credit card" in raw.lower() and "bill" in raw.lower()
    ):
        return _parse_federal_onecard_statement_sms(raw)
    return None


def _parse_icici_statement_sms(raw: str, received_at: datetime) -> StatementSummary | None:
    t = _normalize(raw)
    # "ICICI Bank Credit Card XX0001 Statement is sent to ch...
    #  Total of Rs 1,176.09 or minimum of Rs 100.00 is due by 23-DEC-26."
    m = re.search(
        r"ICICI\s+Bank\s+Credit\s+Card\s+XX(\d{4})\s+Statement\s+is\s+sent\b.*?"
        r"Total\s+of\s+Rs\.?\s*([\d,]+(?:\.\d+)?)\s+"
        r"or\s+minimum\s+of\s+Rs\.?\s*([\d,]+(?:\.\d+)?)\s+"
        r"is\s+due\s+by\s+(\d{2}-[A-Z]{3}-\d{2})",
        t, re.I,
    )
    if not m:
        return None
    total = _amt(m[2])
    if total is None:
        return None
    return StatementSummary(
        total_due=total,
        min_due=_amt(m[3]),
        due_date=_date(m[4], received_at),
        statement_period="",
        last4=m[1],
    )


def _parse_federal_onecard_statement_sms(raw: str) -> StatementSummary | None:
    t = _normalize(raw)
    # "Your Federal Bank One Credit Card bill of Rs. 3,648.81 is ready.
    #  Pay by 31 Dec, 2026 via the OneCard app: ..."
    m = re.search(
        r"Federal\s+Bank\s+One\s+Credit\s+Card\s+bill\s+of\s+Rs\.?\s*([\d,]+(?:\.\d+)?)\s+"
        r"is\s+ready\.\s*Pay\s+by\s+(\d{1,2}\s+[A-Za-z]{3},?\s+\d{4})",
        t, re.I,
    )
    if not m:
        # Older wording —
        # "Hi, Hope you love using your Federal One Credit Card! Your June-2026
        #  bill of Rs.722.00 is ready. Please pay by 01 Jul, 2026 through the
        #  OneCard app. View statement: 1crd.in/OneCrd/bill"
        # No card number in the text; the resolver falls back to the person's
        # sole Federal Bank credit card.
        m = re.search(
            r"One\s+Credit\s+Card!?\s+Your\s+([A-Za-z]+-\d{4})\s+bill\s+of\s+(?:INR|Rs\.?)\s*"
            r"([\d,]+(?:\.\d+)?)\s+is\s+ready\.\s*(?:Please\s+)?[Pp]ay\s+by\s+"
            r"(\d{1,2}\s+[A-Za-z]{3},?\s+\d{4})",
            t, re.I,
        )
        if not m:
            return None
        total = _amt(m[2])
        if total is None:
            return None
        try:
            due_date = datetime.strptime(m[3].replace(",", "").strip(), "%d %b %Y").date()
        except ValueError:
            return None
        return StatementSummary(
            total_due=total,
            min_due=None,
            due_date=due_date,
            statement_period="",
            last4=None,
        )
    if not m:
        return None
    total = _amt(m[1])
    if total is None:
        return None
    try:
        due_date = datetime.strptime(m[2].replace(",", "").strip(), "%d %b %Y").date()
    except ValueError:
        return None
    return StatementSummary(
        total_due=total,
        min_due=None,
        due_date=due_date,
        statement_period="",
        last4=None,
    )


def parse_balance_sms(raw: str, sender: str, received_at: datetime) -> BalanceSnapshot | None:
    """
    Parse a balance-only snapshot SMS (no transaction) into BalanceSnapshot.
    Example (HDFC):
      "Available Bal in HDFC Bank A/c XX6816 as on yesterday:10-DEC-26 is INR 16,119.56."
    """
    if "hdfc" not in sender.lower():
        return None
    t = _normalize(raw)
    m = re.search(
        r"Available\s+Bal\s+in\s+HDFC\s+Bank\s+A/c\s+XX(\d{4})\s+as\s+on\s+"
        r"(?:yesterday\s*:\s*)?(\d{2}-[A-Z]{3}-\d{2})\s+is\s+INR\s+([\d,]+(?:\.\d+)?)",
        t, re.I,
    )
    if not m:
        return None
    bal = _amt(m[3])
    if bal is None:
        return None
    return BalanceSnapshot(
        bank="hdfc",
        account_last4=m[1],
        as_of_date=_date(m[2], received_at),
        balance=bal,
        account_kind="savings",
    )


def _parse_axis_statement_sms(raw: str, received_at: datetime) -> StatementSummary | None:
    t = _normalize(raw)
    # "Your statement for Axis Bank Credit Card no. XX5184 is generated.
    #  Due on: 01-08-26 Total amt: INR Dr. 1323.1 Min amt due: INR Dr. 100.00
    #  Pay at axis.bank.in/ccpaynow" — arrives as a multi-part SMS; the amount/
    # due-date fields are all in the first part, so a truncated "Pay at..." tail
    # doesn't matter. "Dr." (debit, i.e. amount owed) is an optional prefix on
    # zero-or-more of the two amounts — strip it, the figures are already
    # unsigned "amount owed" values.
    m = re.search(
        r"Your statement for Axis Bank Credit Card no\. XX(\d{4}) is generated\.\s+"
        r"Due on:\s*(\d{2}-\d{2}-\d{2})\s+"
        r"Total amt:\s*INR\s*(?:Dr\.\s*)?([\d,]+(?:\.\d+)?)\s+"
        r"Min amt due:\s*INR\s*(?:Dr\.\s*)?([\d,]+(?:\.\d+)?)",
        t, re.I,
    )
    if m:
        total = _amt(m[3])
        if total is None:
            return None
        return StatementSummary(
            total_due=total,
            min_due=_amt(m[4]),
            due_date=_date(m[2], received_at),
            statement_period="",
            last4=m[1],
        )

    # Payment reminder (not the statement-generated alert) —
    #   "Payment of INR 3384.93 for Axis Bank Credit Card no. XX0763 is due on
    #    01-01-27 with minimum amount due of INR 100. Ignore if paid."
    # Carries the same bill fields, so it feeds the same CC bill upsert/reconcile.
    m = re.search(
        r"Payment\s+of\s+(?:INR|Rs\.?)\s*([\d,]+(?:\.\d+)?)\s+for\s+(?:your\s+)?Axis\s+Bank\s+"
        r"Credit\s+Card\s*(?:no\.?|number)?\s*[Xx]*(\d{4})\s+is\s+due\s+(?:on|by)\s+([^\s.]+)"
        r"(?:\s+with\s+minimum\s+amount\s+due\s+of\s+(?:INR|Rs\.?)\s*([\d,]+(?:\.\d+)?))?",
        t, re.I,
    )
    if m:
        total = _amt(m[1])
        if total is None:
            return None
        return StatementSummary(
            total_due=total,
            min_due=_amt(m[4]) if m[4] else None,
            due_date=_date(m[3], received_at),
            statement_period="",
            last4=m[2],
        )

    return None


# ── Kotak Bank ────────────────────────────────────────────────────────────────

def _parse_kotak(raw: str, received_at: datetime) -> ParsedSMS | None:
    t = _normalize(raw)

    # UPI payment — "Sent Rs.{amt} from Kotak Bank AC X{last4} to {vpa} on {date}.UPI Ref {ref}."
    # Also seen: "A/c" instead of "AC", and a space before "UPI Ref" instead of none.
    m = re.search(
        r"Sent Rs\.([\d,]+(?:\.\d+)?)\s+from Kotak Bank A/?C X(\d{4})\s+to\s+(.+?)\s+on\s+(\d{2}-\d{2}-\d{2})\.\s*UPI Ref\s+(\d+)",
        t, re.I,
    )
    if m:
        a = _amt(m[1])
        return a and ParsedSMS(
            amount=a, txn_type=TxnType.standard, direction="debit",
            txn_date=_date(m[4], received_at),
            account_last4=m[2], account_kind="savings", bank="kotak",
            merchant=m[3].strip(), txn_ref=m[5], description_raw=raw,
            available_balance=_extract_savings_balance(t),
        )

    # 10. CC cashback credit —
    #     "Congratulations! INR 10 cashback has been credited to your Airtel Axis Bank Credit Card no. XX0763 for NOV'26 spends."
    m = re.search(
        r"INR\s+([\d,]+(?:\.\d+)?)\s+cashback\s+has\s+been\s+credited\s+to\s+your\s+.*?Credit\s+Card\s+no\.\s*XX(\d{4})\b",
        t, re.I,
    )
    if m:
        a = _amt(m[1])
        if not a:
            return None
        return ParsedSMS(
            amount=a, txn_type=TxnType.refund, direction="credit",
            txn_date=received_at.date(),
            account_last4=m[2], account_kind="cc", bank="axis",
            merchant="Axis Cashback", txn_ref=None, description_raw=raw,
        )

    return None


# ── Pluxee (meal wallet) ──────────────────────────────────────────────────────
# Sender contains "pluxee" across several DLT header prefixes (JM-/JD-/VM-/TX-/
# VD-/VA-Pluxee-S). Unlike bank cards, the wallet has no bank/account context —
# account_kind="wallet" resolves by (last4, "wallet") when a card number is
# present, else by institution="Pluxee" alone (see account_resolver.py).

def _parse_pluxee(raw: str, received_at: datetime) -> ParsedSMS | None:
    t = _normalize(raw)

    # Credit — "Your Pluxee Card has been successfully credited with Rs.{amt}
    # towards Meal Wallet on {Dow Mon DD YYYY HH:MM:SS}. Your current Meal
    # Wallet balance is Rs.{bal}."
    # A meal-wallet credit is an employer benefit with no matching outflow
    # elsewhere in the ledger (unlike a self-funded wallet top-up) — kept as
    # a normal standard credit rather than txn_type=transfer, so it counts
    # toward income/net-worth like a salary credit does.
    m = re.search(
        r"Pluxee Card has been successfully credited with Rs\.?([\d,]+(?:\.\d+)?)\s+"
        r"towards Meal Wallet on\s+(.+?)\.\s*Your current Meal Wallet balance is Rs\.?([\d,]+(?:\.\d+)?)",
        t, re.I,
    )
    if m:
        a = _amt(m[1])
        if a:
            return ParsedSMS(
                amount=a, txn_type=TxnType.standard, direction="credit",
                txn_date=_date(m[2], received_at),
                account_last4="", account_kind="wallet", bank="Pluxee",
                merchant=None, txn_ref=extract_reference_value(t), description_raw=raw,
                available_balance=_amt(m[3]),
            )

    # Debit — "Rs. {amt} spent from Pluxee Meal wallet, card no.xx{last4} on
    # {D-M-YYYY} {H:M:S} at {merchant} . Avl bal Rs.{bal}. Not you call ..."
    # card no. is sometimes blank in real samples — last4 falls back to "".
    m = re.search(
        r"Rs\.?\s*([\d,]+(?:\.\d+)?)\s+spent from Pluxee\s+Meal wallet,\s*card no\.?\s*"
        r"(?:xx)?(\d{0,4})\s+on\s+([\d-]+)\s+[\d:]+\s+at\s+(.+?)\s*\.\s*Avl bal Rs\.?([\d,]+(?:\.\d+)?)",
        t, re.I,
    )
    if m:
        a = _amt(m[1])
        if a:
            return ParsedSMS(
                amount=a, txn_type=TxnType.standard, direction="debit",
                txn_date=_date(m[3], received_at),
                account_last4=m[2], account_kind="wallet", bank="Pluxee",
                merchant=m[4].strip(), txn_ref=extract_reference_value(t), description_raw=raw,
                available_balance=_amt(m[5]),
            )

    return None


# ── Amazon Pay Balance (via Juspay SMS gateway) ────────────────────────────────
# Sender contains "juspay" (CP-JUSPAY / AX-JUSPAY in real samples, with and
# without a "-S" DLT suffix). No date or account identifier appears in the
# message at all — txn_date falls back to received_at, and account resolution
# is institution-only ("Amazon Pay", no last4). Debit-only: no load/top-up SMS
# format has been observed via this gateway, so the wallet's balance still
# tracks correctly via available_balance but top-ups themselves won't appear
# as separate ledger entries. Two real wordings for the balance figure exist
# ("Updated Balance: RsX" and "Updated Balance is RsX") — both handled.

def _parse_amazonpay_balance(raw: str, received_at: datetime) -> ParsedSMS | None:
    t = _normalize(raw)

    m = re.search(
        r"Payment of Rs\.?\s*([\d,]+(?:\.\d+)?)\s+using Apay Balance successful at\s+"
        r"(.+?)\.\s*Updated Balance\s*(?:is|:)\s*Rs\.?\s*([\d,]+(?:\.\d+)?)",
        t, re.I,
    )
    if not m:
        return None
    a = _amt(m[1])
    if not a:
        return None
    return ParsedSMS(
        amount=a, txn_type=TxnType.standard, direction="debit",
        txn_date=received_at.date(),
        account_last4="", account_kind="wallet", bank="Amazon Pay",
        merchant=m[2].strip(), txn_ref=extract_reference_value(t), description_raw=raw,
        available_balance=_amt(m[3]),
    )


# ── Airtel Wallet ───────────────────────────────────────────────────────────────
# Sender contains "airbnk". A toll/FASTag payment format also exists in real
# data but the only sample captured was truncated by a 160-char diagnostic
# preview — not built blind. No date in any of these formats → falls back to
# received_at, same as Amazon Pay Balance.

def _parse_airtel_wallet(raw: str, received_at: datetime) -> ParsedSMS | None:
    t = _normalize(raw)

    # Credit — "Hello! You have added Rs.{amt} in your Airtel Payments Bank
    # wallet. Avl Bal Rs.{bal}. Txn ID. {id}..." — this is a self-funded top-up
    # (from the user's own bank account, same as Amazon Pay Wallet reload),
    # not new money, so it's a transfer and stays excluded from spend/income —
    # unlike Pluxee's employer-funded meal credit, which counts as income.
    m = re.search(
        r"You have added Rs\.?\s*([\d,]+(?:\.\d+)?)\s+in your Airtel Payments Bank wallet\.\s*"
        r"Avl Bal Rs\.?([\d,]+(?:\.\d+)?)",
        t, re.I,
    )
    if m:
        a = _amt(m[1])
        if a:
            return ParsedSMS(
                amount=a, txn_type=TxnType.transfer, direction="credit",
                txn_date=received_at.date(),
                account_last4="", account_kind="wallet", bank="Airtel",
                merchant=None, txn_ref=extract_reference_value(t), description_raw=raw,
                available_balance=_amt(m[2]),
            )

    # Debit — "You have successfully done a Airtel Postpaid bill payment for
    # {phone} of Rs.{amt} from Wallet {phone}. Avl bal Rs.{bal}"
    m = re.search(
        r"Airtel Postpaid bill payment for\s+(\S+)\s+of Rs\.?([\d,]+(?:\.\d+)?)\s+"
        r"from Wallet\s+\S+\.?\s*Avl bal Rs\.?([\d,]+(?:\.\d+)?)",
        t, re.I,
    )
    if m:
        a = _amt(m[2])
        if a:
            return ParsedSMS(
                amount=a, txn_type=TxnType.standard, direction="debit",
                txn_date=received_at.date(),
                account_last4="", account_kind="wallet", bank="Airtel",
                merchant=f"Airtel Postpaid ({m[1]})", txn_ref=extract_reference_value(t), description_raw=raw,
                available_balance=_amt(m[3]),
            )

    # Debit — generic merchant payment: "You have made a payment to {merchant}
    # of Rs.{amt} from Wallet {phone} Avl Bal Rs.{bal}. Tnx ID {id}..."
    m = re.search(
        r"You have made a payment to\s+(.+?)\s+of Rs\.?([\d,]+(?:\.\d+)?)\s+"
        r"from Wallet\s+\S+\s+Avl Bal Rs\.?([\d,]+(?:\.\d+)?)",
        t, re.I,
    )
    if m:
        a = _amt(m[2])
        if a:
            return ParsedSMS(
                amount=a, txn_type=TxnType.standard, direction="debit",
                txn_date=received_at.date(),
                account_last4="", account_kind="wallet", bank="Airtel",
                merchant=m[1].strip(), txn_ref=extract_reference_value(t), description_raw=raw,
                available_balance=_amt(m[3]),
            )

    return None


# ── YES BANK ──────────────────────────────────────────────────────────────────

def _parse_yes(raw: str, received_at: datetime) -> ParsedSMS | None:
    t = _normalize(raw)

    # 1. CC spend (INR or Forex) —
    #    "INR 230.00 spent on YES BANK Card X5236 @UPI_VALUE MART SUPER M 18-10-2026 11:00:17 am. Avl Lmt INR 456,547.77..."
    #    "USD 1.36 spent on YES BANK Card X6109 @COMMANDCODE.AI 04-12-2026 07:37:44 am. Avl Lmt INR 458,103.00..."
    #    The HH:MM:SS time is optional — newer alerts read
    #    "... @UPI AL SABA RESTAURANT 13-12-2026 pm. Avl Lmt INR ..." with no time.
    m = re.search(
        r"\b([A-Z]{3})\s+([\d,]+(?:\.\d+)?)\s+spent on YES BANK Card\s+X?(\d{4})\s+"
        r"@(.+?)\s+(\d{2}-\d{2}-\d{4})(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?\s*(?:am|pm)?",
        t, re.I,
    )
    if m:
        ccy = m[1].upper()
        fx_amt = _amt(m[2])
        if fx_amt and fx_amt > 0:
            merchant = m[4].strip()
            is_forex = ccy != "INR"
            desc = f"[{ccy} {m[2].replace(',', '').strip()}] {raw}" if is_forex else raw
            return ParsedSMS(
                amount=Decimal("0.00") if is_forex else fx_amt,
                txn_type=_classify(merchant, raw),
                direction="debit",
                txn_date=_date(m[5], received_at),
                account_last4=m[3],
                account_kind="cc",
                bank="yes",
                merchant=merchant,
                txn_ref=extract_reference_value(t),
                description_raw=desc,
                fx_currency=ccy if is_forex else None,
                fx_amount=fx_amt if is_forex else None,
            )

    # 2. CC payment received ack —
    #    "Dear Cardmember, payment of Rs.14,011.95 is received towards your YES BANK Credit Card ending 5236..."
    m = re.search(
        r"payment of Rs\.?\s*([\d,]+(?:\.\d+)?)\s+is received towards your YES BANK Credit Card ending\s+(\d{4})",
        t, re.I,
    )
    if m:
        a = _amt(m[1])
        if a and a > 0:
            return ParsedSMS(
                amount=a,
                txn_type=TxnType.cc_payment,
                direction="credit",
                txn_date=received_at.date(),
                account_last4=m[2],
                account_kind="cc",
                bank="yes",
                merchant=None,
                txn_ref=extract_reference_value(t),
                description_raw=raw,
            )

    # 3. Payment received — newer wording. The card number after "ending" is
    #    often missing in real alerts, so it's optional:
    #    "An amount of INR 1345.4 received on your YES BANK Credit Card ending
    #     5236 from UPI RF 308753002817 on 25-12-26. Current Total Amount Due
    #     is INR 2181.82 and Min Amount Due INR 200 due on 05-01-27. - YES BANK LTD"
    m = re.search(
        r"An\s+amount\s+of\s+(?:INR|Rs\.?)\s*([\d,]+(?:\.\d+)?)\s+received\s+on\s+your\s+"
        r"YES\s+BANK\s+Credit\s+Card\s+ending(?:\s+(\d{4}))?\s+from\s+UPI\s+RF\s+(\d+)\s+"
        r"on\s+(\d{2}-\d{2}-\d{2})",
        t, re.I,
    )
    if m:
        a = _amt(m[1])
        if a and a > 0:
            outcome = re.search(
                r"Current\s+Total\s+Amount\s+Due\s+is\s+(?:INR|Rs\.?)\s*([\d,]+(?:\.\d+)?)\s+"
                r"and\s+Min(?:imum)?\s+Amount\s+Due\s+(?:INR|Rs\.?)\s*([\d,]+(?:\.\d+)?)\s+"
                r"due\s+on\s+(\d{2}-\d{2}-\d{2})",
                t, re.I,
            )
            return ParsedSMS(
                amount=a,
                txn_type=TxnType.cc_payment,
                direction="credit",
                txn_date=_date(m[4], received_at),
                account_last4=m[2] or "",
                account_kind="cc",
                bank="yes",
                merchant=None,
                txn_ref=m[3],
                description_raw=raw,
                cc_total_due=_amt(outcome[1]) if outcome else None,
                cc_min_due=_amt(outcome[2]) if outcome else None,
                cc_due_date=_date(outcome[3], received_at) if outcome else None,
            )

    return None


# ── YES BANK CC statement SMS ────────────────────────────────────────────────

def _parse_yes_statement_sms(raw: str, received_at: datetime) -> StatementSummary | None:
    t = _normalize(raw)
    # "YES BANK Credit Card XX5236 DEC-26 statement: Total due INR 3527.22
    #  Min due INR 200.00 Due by 05-JAN-2027. Pay full outstanding ..."
    m = re.search(
        r"YES\s+BANK\s+Credit\s+Card\s*(?:no\.?\s*)?(?:XX|X|\*)?\s*(\d{4})\s+"
        r"(?:[A-Z]{3}-\d{2}\s+)?statement:\s*Total\s+due\s+(?:INR|Rs\.?)\s*([\d,]+(?:\.\d+)?)\s+"
        r"(?:Min(?:imum)?\s+(?:due|amount\s+due)\s+(?:INR|Rs\.?)\s*([\d,]+(?:\.\d+)?)\s*)?"
        r"Due\s+by\s+(\d{1,2}-[A-Za-z]{3}-\d{4})",
        t, re.I,
    )
    if not m:
        return None
    total = _amt(m[2])
    if total is None:
        return None
    return StatementSummary(
        total_due=total,
        min_due=_amt(m[3]) if m[3] else None,
        due_date=_date(m[4], received_at),
        statement_period="",
        last4=m[1],
    )


def _parse_federal_onecard(raw: str, received_at: datetime) -> ParsedSMS | None:
    t = _normalize(raw)
    # "Your bill of Rs. 78.00 at Fpl Technologies Pr has been cleared with your
    #  Federal Bank  One Credit Card xxXX3290. To dispute, click: https://1crd.in/OneCrd/HQL"
    m = re.search(
        r"Your\s+bill\s+of\s+Rs\.?\s*([\d,]+(?:\.\d+)?)\s+at\s+(.+?)\s+"
        r"has\s+been\s+cleared\s+with\s+your\s+Federal\s+Bank\s+One\s+Credit\s+Card\s+"
        r"(?:xx)+(\d{4})\b",
        t, re.I,
    )
    if m:
        a = _amt(m[1])
        if a:
            merchant = m[2].strip()
            return ParsedSMS(
                amount=a,
                txn_type=_classify(merchant, raw),
                direction="debit",
                txn_date=received_at.date(),
                account_last4=m[3],
                account_kind="cc",
                bank="federal",
                merchant=merchant,
                txn_ref=None,
                description_raw=raw,
            )

    # "You've paid Rs. 100.17 at Openai *chatgpt Subscr with your Federal Bank
    #  One Credit Card xxXX3290 and earned reward points. To dispute, click: ..."
    m = re.search(
        r"You'?ve\s+paid\s+(?:INR|Rs\.?)\s*([\d,]+(?:\.\d+)?)\s+at\s+(.+?)\s+with\s+your\s+"
        r"Federal\s+Bank\s+One\s+Credit\s+Card\s+(?:[Xx]+)(\d{4})\b",
        t, re.I,
    )
    if m:
        a = _amt(m[1])
        if a:
            merchant = m[2].strip()
            return ParsedSMS(
                amount=a,
                txn_type=_classify(merchant, raw),
                direction="debit",
                txn_date=received_at.date(),
                account_last4=m[3],
                account_kind="cc",
                bank="federal",
                merchant=merchant,
                txn_ref=None,
                description_raw=raw,
            )
    return None


# ── Axios rules fallback ──────────────────────────────────────────────────────
# Used when the hand-written parser returns None.
# Loads data/sms-ref-data/rules.json and tries all transaction patterns for
# the matching bank. Extracts: amount, pan, date, merchant, txn_ref.

_RULES_PATH = Path(__file__).parent.parent / "data" / "sms-ref-data" / "rules.json"

_SENDER_BANK_MAP = {
    "hdfcbk": "HDFC Bank",
    "axisbk": "Axis Bank",
    "kotakb": "Kotak Mahindra Bank",
}


@lru_cache(maxsize=1)
def _load_axios_rules() -> dict:
    if not _RULES_PATH.exists():
        return {}
    with open(_RULES_PATH) as f:
        data = json.load(f)
    index: dict = {}
    for rule in data.get("rules", []):
        name = rule.get("full_name", "")
        txn_patterns = [p for p in rule.get("patterns", []) if p.get("sms_type") == "transaction"]
        if txn_patterns:
            index[name] = txn_patterns
    return index


def _axios_fallback(raw: str, sender: str, received_at: datetime) -> ParsedSMS | None:
    rules = _load_axios_rules()
    if not rules:
        return None
    bank_key = next((k for k in _SENDER_BANK_MAP if k in sender.lower()), None)
    if not bank_key:
        return None
    rule_name = _SENDER_BANK_MAP[bank_key]
    bank_short = bank_key.replace("bk", "")
    t = _normalize(raw)

    for p in rules.get(rule_name, []):
        try:
            m = re.search(p["regex"], t)
        except re.error:
            continue
        if not m:
            continue
        fields = p.get("data_fields", {})

        # amount
        amt_f = fields.get("amount", {})
        gid = amt_f.get("group_id", -1) if isinstance(amt_f, dict) else -1
        if gid <= 0 or gid > len(m.groups()):
            continue
        a = _amt(m.group(gid))
        if not a:
            continue

        # direction
        tt = fields.get("transaction_type", {})
        if isinstance(tt, dict) and tt.get("type"):
            direction = "debit" if "debit" in str(tt["type"]).lower() else "credit"
        elif isinstance(tt, dict) and tt.get("group_id", -1) > 0:
            g = m.group(tt["group_id"]) or ""
            direction = "debit" if "debit" in g.lower() else "credit"
        else:
            continue

        # pan → last4
        pan_f = fields.get("pan", {})
        pan_gid = pan_f.get("group_id", -1) if isinstance(pan_f, dict) else -1
        if pan_gid <= 0 or pan_gid > len(m.groups()):
            continue
        pan_raw = (m.group(pan_gid) or "").strip()
        last4 = pan_raw[-4:] if len(pan_raw) >= 4 else None
        if not last4:
            continue

        # date
        date_f = fields.get("date", {})
        date_gid = date_f.get("group_id", -1) if isinstance(date_f, dict) else -1
        txn_date = received_at.date()
        if 0 < date_gid <= len(m.groups()):
            ds = (m.group(date_gid) or "").strip()
            if ds:
                txn_date = _date(ds, received_at)

        # merchant (pos)
        pos_f = fields.get("pos", {})
        pos_gid = pos_f.get("group_id", -1) if isinstance(pos_f, dict) else -1
        merchant = None
        if 0 < pos_gid <= len(m.groups()):
            merchant = (m.group(pos_gid) or "").strip() or None

        # txn_ref (network_reference_id)
        nref_f = fields.get("network_reference_id", {})
        nref_gid = nref_f.get("group_id", -1) if isinstance(nref_f, dict) else -1
        txn_ref = None
        if 0 < nref_gid <= len(m.groups()):
            txn_ref = (m.group(nref_gid) or "").strip() or None

        account_kind = "cc" if "credit" in p.get("account_type", "").lower() else "savings"

        return ParsedSMS(
            amount=a, txn_type=_classify(merchant, raw),
            direction=direction, txn_date=txn_date,
            account_last4=last4, account_kind=account_kind, bank=bank_short,
            merchant=merchant, txn_ref=txn_ref, description_raw=raw,
        )
    return None


# ── Generic fallback ──────────────────────────────────────────────────────────
# Last resort for banks without a bespoke parser (SBI, IDFC, IDBI, IndusInd, …)
# and new phrasing from known banks. Deliberately strict: it needs a past-tense
# debit/credit verb, an INR amount, and an account/card last-4 — so promotional
# or informational texts from bank senders are not booked as transactions.

_GENERIC_BANK_FROM_SENDER = [
    ("hdfc", "HDFC"), ("axis", "Axis"), ("icici", "ICICI"), ("kotak", "Kotak"),
    ("sbi", "SBI"), ("idfc", "IDFC"), ("idbi", "IDBI"), ("indus", "IndusInd"),
    ("yes", "YES"), ("federal", "Federal"),
]


def _parse_generic(raw: str, sender: str, received_at: datetime) -> ParsedSMS | None:
    t = _normalize(raw)

    # Redundant confirmations the dedicated parsers deliberately skip.
    if re.search(r"NACH debit towards .+?with UMRN", t, re.I):
        return None
    if re.search(r"RECEIVED TOWARDS YOUR CREDIT CARD", t, re.I):
        return None

    verb = re.search(r"\b(debited|credited|spent|withdrawn|deducted)\b", t, re.I)
    if not verb:
        return None
    direction = "credit" if verb.group(1).lower() == "credited" else "debit"

    amt_m = re.search(r"(?:Rs\.?|INR)\s*([\d,]+(?:\.\d+)?)", t, re.I)
    if not amt_m:
        return None
    amount = _amt(amt_m.group(1))
    if not amount or amount <= 0:
        return None

    # Account masks come in many widths (XX1234, NN26953, XX390129, …): grab the
    # full digit run and take its trailing 4, instead of requiring exactly 4.
    last4_m = re.search(r"(?:A/?c|acct|account|card)\b[^0-9]{0,24}?(\d{4,})\b", t, re.I)
    last4 = last4_m.group(1)[-4:] if last4_m else None
    if last4 is None:
        masked_m = re.search(r"\b[X*]{1,2}(\d{4})\b", t)
        last4 = masked_m.group(1) if masked_m else None
    if last4 is None:
        return None

    is_cc = bool(re.search(r"\bcredit\s*card\b|\bcard\b", t, re.I)) and not re.search(
        r"\bA/?c\b|\baccount\b", t, re.I
    )

    bank = None
    sl = sender.lower()
    for needle, name in _GENERIC_BANK_FROM_SENDER:
        if needle in sl:
            bank = name
            break

    merchant = None
    mm = re.search(r"\b(?:to|at|@)\s+(.+?)(?:\s+on\s+\d|\s+ref\b|\s*\.|$)", t, re.I)
    if mm:
        merchant = mm.group(1).strip(" .")

    tok = _find_date_token(t)
    return ParsedSMS(
        amount=amount,
        txn_type=_classify(merchant, t),
        direction=direction,
        txn_date=_date(tok, received_at) if tok else received_at.date(),
        account_last4=last4,
        account_kind="cc" if is_cc else "savings",
        bank=bank,
        merchant=merchant,
        txn_ref=extract_reference_value(t),
        description_raw=raw,
    )
