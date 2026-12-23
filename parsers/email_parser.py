"""
Bank transaction alert email parser.

Input : raw RFC822 bytes (or a plain-text/HTML body string) + sender address + subject
Output: ParsedEmail dataclass, or None if the email is not a transaction alert.

Supported banks (from real email samples):
  HDFC  (sender contains hdfcbank) — CC UPI alerts
  Axis  (sender contains axis.bank) — CC purchases, savings UPI/NEFT debits/credits

Dedup strategy (mirrors sms_parser):
  - UPI/NEFT/IMPS ref present → txn_ref = normalized reference
  - No ref (e.g. card swipe) → txn_ref = None, Tier-1 fuzzy match handles dedup

description_raw: stored as the cleaned plain-text body (verbatim per CLAUDE.md §3).
"""

from __future__ import annotations

import email as _email
import email.policy
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser

try:
    from api.models.transactions import TxnType
except ImportError:
    from enum import Enum
    class TxnType(str, Enum):  # type: ignore[no-redef]
        standard   = "standard"
        transfer   = "transfer"
        cc_payment = "cc_payment"
        refund     = "refund"
        investment = "investment"

from parsers.base import BalanceSnapshot, StatementSummary
from parsers.reference import extract_reference_value

logger = logging.getLogger(__name__)

# Fallback account_last4 for emails that confirm a transaction (e.g. an Axis
# "credited to beneficiary" NEFT notice) without revealing any account digits
# anywhere in the message. Never a real card/account suffix — callers that
# surface "unknown account" suggestions from ingest_events must exclude it.
NO_ACCOUNT_SENTINEL = "0000"


@dataclass
class ParsedEmail:
    amount:        Decimal
    txn_type:      TxnType
    direction:     str           # "debit" | "credit"
    txn_date:      date
    account_last4: str           # last 4 digits of card/account
    account_kind:  str           # "cc" | "savings"
    bank:          str           # "hdfc" | "axis"
    merchant:      str | None    # merchant name or VPA if available
    txn_ref:       str | None    # UPI/NEFT/IMPS reference — primary dedup key
    description_raw: str         # verbatim cleaned body — never truncate
    # Foreign-currency card swipe: the original value. amount is then 0 (unless
    # the alert itself carried an INR figure), and the statement settles the INR.
    fx_currency: str | None = None
    fx_amount: Decimal | None = None


# ── HTML → plain text ────────────────────────────────────────────────────────

class _HTMLStripper(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._parts: list[str] = []
        self._skip = False

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in ("script", "style"):
            self._skip = True

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style"):
            self._skip = False

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self._parts.append(data)

    def get_text(self) -> str:
        return " ".join(self._parts)


def _strip_html(html: str) -> str:
    p = _HTMLStripper()
    try:
        p.feed(html)
    except Exception:
        pass
    return re.sub(r"\s+", " ", p.get_text()).strip()


# Matches CSS @-rule blocks (e.g. @media { ... { ... } }) including nested braces.
_CSS_AT_RULE_RE = re.compile(
    r"@[\w-]+[^{]*\{(?:[^{}]*|\{[^{}]*\})*\}", re.DOTALL
)
_STYLE_TAG_RE = re.compile(r"<style[^>]*>.*?</style>", re.DOTALL | re.IGNORECASE)
_HTML_TAG_RE  = re.compile(r"<[^>]+>")


def _clean_plain(text: str) -> str:
    """Strip HTML tags and embedded CSS from a nominally plain-text body."""
    text = _STYLE_TAG_RE.sub(" ", text)
    text = _CSS_AT_RULE_RE.sub(" ", text)
    text = _HTML_TAG_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


# ── MIME body extraction ─────────────────────────────────────────────────────

def extract_email_body(raw_bytes: bytes) -> str:
    """
    Extract the best plain-text body from a raw RFC822 message.

    Walks all MIME parts (handles multipart/related, multipart/alternative);
    uses get_payload(decode=True) so base64 and quoted-printable are decoded.
    Prefers text/plain; falls back to stripping text/html.
    Returns empty string on failure.
    """
    try:
        msg = _email.message_from_bytes(raw_bytes, policy=email.policy.default)
        plain = ""
        html = ""
        for part in msg.walk():
            # Skip attachments
            if "attachment" in (part.get("Content-Disposition") or ""):
                continue
            ct = part.get_content_type()
            if ct == "text/plain" and not plain:
                payload = part.get_payload(decode=True)
                if payload:
                    charset = part.get_content_charset("utf-8") or "utf-8"
                    plain = payload.decode(charset, errors="replace")
            elif ct == "text/html" and not html:
                payload = part.get_payload(decode=True)
                if payload:
                    charset = part.get_content_charset("utf-8") or "utf-8"
                    html = payload.decode(charset, errors="replace")
        if plain:
            cleaned = _clean_plain(plain)
            if cleaned and cleaned.lower() != "null":
                return cleaned
        if html:
            return _strip_html(html)
    except Exception as e:
        logger.debug("email_parser: body extraction failed: %s", e)
    return ""


# ── Date helpers ─────────────────────────────────────────────────────────────

_MON = {"jan":1,"feb":2,"mar":3,"apr":4,"may":5,"jun":6,
        "jul":7,"aug":8,"sep":9,"oct":10,"nov":11,"dec":12}

def _parse_date(text: str, received_at: datetime) -> date:
    """
    Try several date formats found in real bank emails.
    Falls back to received_at.date() if none match.
    """
    t = text.strip()
    # "04 Jun, 2026" or "04 Jun 2026"
    m = re.search(r"(\d{1,2})\s+([A-Za-z]{3}),?\s+(\d{4})", t)
    if m:
        try:
            return date(int(m.group(3)), _MON[m.group(2).lower()], int(m.group(1)))
        except (KeyError, ValueError):
            pass
    # "23-DEC-2026" (DD-MON-YYYY) — HDFC New Deposit Alert emails
    m = re.search(r"(?<!\d)(\d{1,2})-([A-Za-z]{3})-(\d{4})(?!\d)", t)
    if m:
        try:
            return date(int(m.group(3)), _MON[m.group(2).lower()], int(m.group(1)))
        except (KeyError, ValueError):
            pass
    # ISO "2026-12-10" — checked first so the DD-MM-YY pattern below can never
    # grab its tail ("26-12-10" → 2010-12-26).
    m = re.search(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)", t)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass
    # "04-06-26" (DD-MM-YY). The lookarounds stop it from matching the tail of
    # an ISO "2026-12-10" (which would otherwise parse as 26-12-10 → 2010-12-26).
    m = re.search(r"(?<!\d)(\d{2})-(\d{2})-(\d{2})(?!\d)", t)
    if m:
        try:
            yr = 2000 + int(m.group(3))
            return date(yr, int(m.group(2)), int(m.group(1)))
        except ValueError:
            pass
    # "06-07-2026" (DD-MM-YYYY, 4-digit year) — Axis's Internal Fund Transfer emails
    m = re.search(r"(?<!\d)(\d{2})-(\d{2})-(\d{4})(?!\d)", t)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            pass
    # "16/07/2026" (DD/MM/YYYY) — ICICI Standing Instruction emails
    m = re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", t)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            pass
    # "April 28, 2026"
    m = re.search(r"([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})", t)
    if m:
        try:
            return date(int(m.group(3)), _MON[m.group(1)[:3].lower()], int(m.group(2)))
        except (KeyError, ValueError):
            pass
    return received_at.date()


def _parse_amount(text: str) -> Decimal | None:
    text = text.replace(",", "")
    m = re.search(r"[\d]+(?:\.\d+)?", text)
    if m:
        try:
            return Decimal(m.group())
        except InvalidOperation:
            pass
    return None


# ── Sender routing ────────────────────────────────────────────────────────────

def _bank_from_sender(sender: str) -> str | None:
    s = sender.lower()
    if "hdfcbank" in s or "hdfc" in s:
        return "hdfc"
    if "axis" in s:
        return "axis"
    if "kotakbank" in s or "kotak" in s:
        return "kotak"
    if "icicibank" in s or "icicibankltd" in s or "icici" in s:
        return "icici"
    if "yes.bank" in s or "yesbank" in s:
        return "yes"
    if "amazonpay" in s:
        return "amazon"
    if "getonecard" in s or "federalbank" in s:
        return "federal"
    return None


# ── Bank-specific parsers ────────────────────────────────────────────────────

def _parse_hdfc(body: str, subject: str, received_at: datetime) -> ParsedEmail | None:
    """
    HDFC Bank alert emails.

    CC UPI debit (variant A - VPA format):
      Subject: "❗  You have done a UPI txn. Check details!"
      Body:    "Rs.40.00 is debited from your HDFC Bank RuPay Credit Card ending 3410
                and credited to VPA paytm.s292lum@pty (Manoj Kumar) on 04 Jun, 2026."

    CC UPI debit (variant B - simple format):
      Body:    "Rs.1286.00 has been debited from your RuPay Credit Card 3410 Paid to paytm-jiomartgrocery@ptybl Date: 14-06-26"

    CC UPI debit (variant C - merchant format):
      Body:    "Rs.3167.00 has been debited from your HDFC Bank RuPay Credit Card XX3410 to myntra2.payu@hdfcbank WWW MYNTRA COM on 26-01-26."
    """
    # CC UPI debit - variant A: is debited + credited to VPA (Manoj Kumar) on <date>
    m = re.search(
        r"Rs\.?([\d,]+(?:\.\d+)?)\s+is\s+debited\s+from\s+your\s+HDFC\s+Bank.*?Credit\s+Card\s+(?:ending\s+)?(\d{4})"
        r".*?credited\s+to\s+VPA\s+([\w.@-]+)\s+\(([^)]+)\)"
        r".*?on\s+([\d\s\w,]+)\.",
        body, re.I | re.S
    )
    if m:
        amt = _parse_amount(m.group(1))
        if amt is None:
            return None
        last4   = m.group(2)
        vpa     = m.group(3)
        payee   = m.group(4).strip()
        dt      = _parse_date(m.group(5), received_at)
        txn_ref = extract_reference_value(body)
        merchant = payee or vpa
        desc = f"UPI {merchant} ({vpa}) - HDFC CC ••{last4}"
        if txn_ref:
            desc = f"{desc} - Ref: {txn_ref}"
        return ParsedEmail(
            amount=amt, txn_type=TxnType.standard, direction="debit",
            txn_date=dt, account_last4=last4, account_kind="cc",
            bank="hdfc",
            merchant=merchant,
            txn_ref=txn_ref,
            description_raw=desc,
        )

    # CC UPI debit - variant B: has been debited ... Paid to <vpa> Date: <date>
    # Handles card formats: "3410", "XX3410", "(ending 3410)"
    m = re.search(
        r"Rs\.?([\d,]+(?:\.\d+)?)\s+has\s+been\s+debited\s+from\s+your\s+(?:RuPay\s+)?Credit\s+Card\s+(?:XX|\(ending\s+)?(\d{4})\)?"
        r".*?Paid\s+to\s+([\w.@-]+)\s+Date:\s*([\d\-\-]+)",
        body, re.I | re.S
    )
    if m:
        amt = _parse_amount(m.group(1))
        if amt is None:
            return None
        last4   = m.group(2)
        vpa     = m.group(3)
        dt      = _parse_date(m.group(4).strip(), received_at)
        txn_ref = extract_reference_value(body)
        desc = f"UPI {vpa} - HDFC CC ••{last4}"
        if txn_ref:
            desc = f"{desc} - Ref: {txn_ref}"
        return ParsedEmail(
            amount=amt, txn_type=TxnType.standard, direction="debit",
            txn_date=dt, account_last4=last4, account_kind="cc",
            bank="hdfc",
            merchant=vpa,
            txn_ref=txn_ref,
            description_raw=desc,
        )

    # CC UPI debit - variant C: has been debited ... to <vpa> [WWW MERCHANT] on <date>
    m = re.search(
        r"Rs\.?([\d,]+(?:\.\d+)?)\s+has\s+been\s+debited\s+from\s+your\s+(?:HDFC\s+Bank\s+)?(?:RuPay\s+)?Credit\s+Card\s+XX?(\d{4})"
        r".*?to\s+([\w.@-]+)\s+(?:WWW\s+)?[\w\s-]+\son\s+([\d\-\-]+)",
        body, re.I | re.S
    )
    if m:
        amt = _parse_amount(m.group(1))
        if amt is None:
            return None
        last4   = m.group(2)
        vpa     = m.group(3)
        dt      = _parse_date(m.group(4).strip(), received_at)
        txn_ref = extract_reference_value(body)
        desc = f"UPI {vpa} - HDFC CC ••{last4}"
        if txn_ref:
            desc = f"{desc} - Ref: {txn_ref}"
        return ParsedEmail(
            amount=amt, txn_type=TxnType.standard, direction="debit",
            txn_date=dt, account_last4=last4, account_kind="cc",
            bank="hdfc",
            merchant=vpa,
            txn_ref=txn_ref,
            description_raw=desc,
        )

    # CC UPI credit (reverse)
    m = re.search(
        r"Rs\.?([\d,]+(?:\.\d+)?)\s+is\s+credited\s+to\s+your\s+HDFC\s+Bank.*?Credit\s+Card\s+ending\s+(\d{4})"
        r".*?on\s+([\d\s\w,]+)\.",
        body, re.I | re.S
    )
    if m:
        amt = _parse_amount(m.group(1))
        if amt is None:
            return None
        last4   = m.group(2)
        dt      = _parse_date(m.group(3), received_at)
        txn_ref = extract_reference_value(body)
        desc = f"UPI Credit - HDFC CC ••{last4}"
        if txn_ref:
            desc = f"{desc} - Ref: {txn_ref}"
        return ParsedEmail(
            amount=amt, txn_type=TxnType.standard, direction="credit",
            txn_date=dt, account_last4=last4, account_kind="cc",
            bank="hdfc", merchant=None, txn_ref=txn_ref,
            description_raw=desc,
        )

    # Savings UPI VPA debit:
    #   Subject: "❗  You have done a UPI txn. Check details!"
    #   Body: "Rs.5000.00 is debited from your account ending 6816 towards VPA
    #          *****************.brk@validhdfc (NSE ZERODHA COINS) on 10-12-26.
    #          UPI transaction reference no.: 104677989715."
    m = re.search(
        r"Rs\.?([\d,]+(?:\.\d+)?)\s+is\s+debited\s+from\s+your\s+account\s+ending\s+(\d{4})"
        r"\s+towards\s+VPA\s+([\w.*@-]+)\s+\(([^)]+)\)\s+on\s+([\d\-]+)\.",
        body, re.I | re.S,
    )
    if m:
        amt = _parse_amount(m.group(1))
        if amt is None:
            return None
        last4 = m.group(2)
        vpa = m.group(3)
        payee = m.group(4).strip()
        dt = _parse_date(m.group(5), received_at)
        ref_m = re.search(r"UPI\s+transaction\s+reference\s+no\.?:\s*(\d+)", body, re.I)
        txn_ref = ref_m.group(1) if ref_m else extract_reference_value(body)
        merchant = payee or vpa
        txn_type = TxnType.investment if "zerodha" in merchant.lower() else TxnType.standard
        desc = f"UPI {merchant} - HDFC ••{last4}"
        if txn_ref:
            desc = f"{desc} - Ref: {txn_ref}"
        return ParsedEmail(
            amount=amt, txn_type=txn_type, direction="debit",
            txn_date=dt, account_last4=last4, account_kind="savings",
            bank="hdfc", merchant=merchant, txn_ref=txn_ref,
            description_raw=desc,
        )

    # Savings account-to-account UPI debit (no card/VPA involved):
    #   "Rs.100000.00 has been debited from account 2087 to account 0051 on 20-05-26."
    # The counterparty's account number doesn't identify a merchant, so it's
    # recorded as the merchant text for context (e.g. "Account 0051").
    m = re.search(
        r"Rs\.?([\d,]+(?:\.\d+)?)\s+has\s+been\s+debited\s+from\s+account\s+(\d{4})"
        r"\s+to\s+account\s+(\d{4})\s+on\s+([\d\-]+)",
        body, re.I
    )
    if m:
        amt = _parse_amount(m.group(1))
        if amt is None:
            return None
        last4      = m.group(2)
        other_acct = m.group(3)
        dt         = _parse_date(m.group(4), received_at)
        txn_ref    = extract_reference_value(body)
        desc = f"UPI Transfer to Account {other_acct} - HDFC ••{last4}"
        if txn_ref:
            desc = f"{desc} - Ref: {txn_ref}"
        return ParsedEmail(
            amount=amt, txn_type=TxnType.standard, direction="debit",
            txn_date=dt, account_last4=last4, account_kind="savings",
            bank="hdfc", merchant=f"Account {other_acct}", txn_ref=txn_ref,
            description_raw=desc,
        )

    # Savings UPI credit:
    #   Subject: "View: Account update for your HDFC Bank A/c"
    #   Body: "Rs.22500.00 has been successfully credited to your HDFC Bank account
    #          ending in 2087. ... a. Date: 03-07-26 b. Sender: VIKRAM CHOPRA
    #          (VPA: 9812340005@yescred) c. UPI Reference No.: 655011195489"
    m = re.search(
        r"Rs\.?([\d,]+(?:\.\d+)?)\s+has\s+been\s+successfully\s+credited\s+to\s+your"
        r"\s+HDFC\s+Bank\s+account\s+ending\s+in\s+(\d{4})"
        r".*?a\.\s+Date:\s*([\d\-]+)"
        r".*?b\.\s+Sender:\s+(.+?)\s+\(VPA:\s*([\w.@:-]+)\)"
        r".*?c\.\s+UPI\s+Reference\s+No\.:\s*(\d+)",
        body, re.I | re.S
    )
    if m:
        amt = _parse_amount(m.group(1))
        if amt is None:
            return None
        last4    = m.group(2)
        dt       = _parse_date(m.group(3), received_at)
        sender   = m.group(4).strip()
        vpa      = m.group(5)
        txn_ref  = m.group(6)
        merchant = sender or vpa
        desc = f"UPI Credit from {merchant} ({vpa}) - HDFC ••{last4} - Ref: {txn_ref}"
        return ParsedEmail(
            amount=amt, txn_type=TxnType.standard, direction="credit",
            txn_date=dt, account_last4=last4, account_kind="savings",
            bank="hdfc", merchant=merchant, txn_ref=txn_ref,
            description_raw=desc,
        )

    # Savings deposit credit (InstaAlert NEFT/IMPS/RTGS/other):
    #   Subject: "New Deposit Alert: Check your A/c balance now!"
    #   Body:    "You have received a credit in your HDFC Bank account.
    #             Details of the transaction:
    #             Amount received: INR 13,499.00
    #             Account: XX1234
    #             Date: 23-DEC-2026
    #             Reference Details: NEFT Cr-IFSC0000001-ACME (INDIA) PVT LTD-JANE DOE-REF123456
    #             Available Balance: INR 24,224.56"
    m = re.search(
        r"received\s+a\s+credit\s+in\s+your\s+HDFC\s+Bank\s+account"
        r".*?Amount\s+received:\s*(?:INR|Rs\.?)\s*([\d,]+(?:\.\d+)?)"
        r".*?Account:\s*[Xx*]*(\d{4})"
        r".*?Date:\s*([\dA-Za-z\-/]+)"
        r".*?Reference\s+Details:\s*(.+?)(?=\s+Available\s+Balance:|\s+For\s+real-time|\s+Thank\s+you|$)",
        body, re.I | re.S,
    )
    if m:
        amt = _parse_amount(m.group(1))
        if amt is None:
            return None
        last4 = m.group(2)
        dt = _parse_date(m.group(3), received_at)
        ref_details = re.sub(r"\s+", " ", m.group(4)).strip()
        merchant: str | None = None
        txn_ref: str | None = None
        parts = [p.strip() for p in ref_details.split("-") if p.strip()]
        if len(parts) >= 4 and re.search(r"\b(NEFT|IMPS|RTGS)\b", parts[0], re.I):
            merchant = parts[2]
            txn_ref = parts[-1]
        elif parts and re.fullmatch(r"[A-Z0-9]{8,}", parts[-1]):
            txn_ref = parts[-1]
        if merchant and txn_ref:
            desc = f"{parts[0]} from {merchant} - HDFC ••{last4} - Ref: {txn_ref}"
        elif txn_ref:
            desc = f"Deposit Credit - HDFC ••{last4} - Ref: {txn_ref}"
        else:
            desc = f"Deposit Credit ({ref_details}) - HDFC ••{last4}"
        return ParsedEmail(
            amount=amt, txn_type=TxnType.standard, direction="credit",
            txn_date=dt, account_last4=last4, account_kind="savings",
            bank="hdfc", merchant=merchant, txn_ref=txn_ref,
            description_raw=desc,
        )

    return None


def _parse_axis(body: str, subject: str, received_at: datetime) -> ParsedEmail | None:
    """
    Axis Bank alert emails.

    CC purchase:
      Subject: "INR 1039.2 spent on credit card no. XX5184"
      Snippet: "Transaction Amount: INR 1039.2 Merchant Name: BLINKIT
                Axis Bank Credit Card No. XX5184 Date ..."

    Savings UPI debit:
      Subject: "INR 50000.00 was debited from your A/c no. XX0129."
      Snippet: "Amount Debited: INR 50000.00 Account Number: XX0129
                Date & Time: 04-06-26, 17:07:50 IST Transaction Info: UPI/"

    NEFT credit:
      Subject: "Your NEFT/RTGS transaction is successful"
      Body:    "Your NEFT Txn. with Ref. no AXOMB11802005348 for Rs. 10000.00
                has been credited to beneficiary : Rohan Verma on April 28, 2026"
    """

    # CC purchase: subject "INR {amt} spent on credit card no. XX{last4}"
    m_subj = re.match(r"INR\s+([\d,]+(?:\.\d+)?)\s+spent\s+on\s+credit\s+card\s+no\.\s+XX(\d{4})", subject, re.I)
    if m_subj:
        amt = _parse_amount(m_subj.group(1))
        last4 = m_subj.group(2)
        if amt:
            merchant = None
            m_merch = re.search(r"Merchant\s+Name\s*[:\-]?\s*([^\n\r]+?)(?:\s+Axis|\s+Date|\s+Card)", body, re.I)
            if m_merch:
                merchant = m_merch.group(1).strip()
            # date from body or subject date prefix e.g. "06-06-2026"
            m_date = re.search(r"Date\s*[&amp;:]*\s*Time\s*[:\-]?\s*([\d\-]+)", body, re.I)
            dt = _parse_date(m_date.group(1) if m_date else "", received_at)
            txn_ref = extract_reference_value(body)
            desc = f"{merchant} - Axis CC ••{last4}" if merchant else f"Axis CC ••{last4} Spend"
            if txn_ref:
                desc = f"{desc} - Ref: {txn_ref}"
            return ParsedEmail(
                amount=amt, txn_type=TxnType.standard, direction="debit",
                txn_date=dt, account_last4=last4, account_kind="cc",
                bank="axis", merchant=merchant, txn_ref=txn_ref,
                description_raw=desc,
            )

    # Savings debit: subject "INR {amt} was debited from your A/c no. XX{last4}"
    m_subj = re.match(r"INR\s+([\d,]+(?:\.\d+)?)\s+was\s+debited\s+from\s+your\s+A/c\s+no\.\s+XX(\d{4})", subject, re.I)
    if m_subj:
        amt = _parse_amount(m_subj.group(1))
        last4 = m_subj.group(2)
        if amt:
            m_date = re.search(r"Date\s*[&amp;:]*\s*Time\s*[:\-]?\s*([\d\-]+)", body, re.I)
            dt = _parse_date(m_date.group(1) if m_date else "", received_at)
            txn_ref = extract_reference_value(body)
            m_info = re.search(r"Transaction\s+Info\s*[:\-]?\s*(\S+)", body, re.I)
            desc = m_info.group(1).strip() if m_info else f"Axis ••{last4} Debit"
            return ParsedEmail(
                amount=amt, txn_type=TxnType.standard, direction="debit",
                txn_date=dt, account_last4=last4, account_kind="savings",
                bank="axis", merchant=None, txn_ref=txn_ref,
                description_raw=desc,
            )

    # Savings credit: subject "INR {amt} was credited to your A/c no. XX{last4}"
    m_subj = re.match(r"INR\s+([\d,]+(?:\.\d+)?)\s+was\s+credited\s+to\s+your\s+A/c\s+no\.\s+XX(\d{4})", subject, re.I)
    if m_subj:
        amt = _parse_amount(m_subj.group(1))
        last4 = m_subj.group(2)
        if amt:
            m_date = re.search(r"Date\s*[&amp;:]*\s*Time\s*[:\-]?\s*([\d\-]+)", body, re.I)
            dt = _parse_date(m_date.group(1) if m_date else "", received_at)
            txn_ref = extract_reference_value(body)
            m_info = re.search(r"Transaction\s+Info\s*[:\-]?\s*(\S+)", body, re.I)
            desc = m_info.group(1).strip() if m_info else f"Axis ••{last4} Credit"
            return ParsedEmail(
                amount=amt, txn_type=TxnType.standard, direction="credit",
                txn_date=dt, account_last4=last4, account_kind="savings",
                bank="axis", merchant=None, txn_ref=txn_ref,
                description_raw=desc,
            )

    # Burgundy/body-based savings alert:
    #   Subject: "Debit/Credit transaction alert for Axis Bank A/c"
    #   Body:    "A/c no. XX0129 has been debited with INR 10000.00 on 03-06-2026
    #             07:43:07 IST by ACH-DR-Groww-0000DMK747BGW"
    m_bdy = re.search(
        r"A/c\s+no\.\s+XX(\d{4})\s+has\s+been\s+(debited|credited)\s+with\s+INR\s+([\d,]+(?:\.\d+)?)"
        r"\s+on\s+([\d\-]+)(?:\s+[\d:]+\s*(?:IST)?)?(?:\s+by\s+(\S+?)\.)?",
        body, re.I
    )
    if m_bdy:
        last4     = m_bdy.group(1)
        direction = "debit" if m_bdy.group(2).lower() == "debited" else "credit"
        amt       = _parse_amount(m_bdy.group(3))
        dt        = _parse_date(m_bdy.group(4), received_at)
        narration = (m_bdy.group(5) or "").strip()
        txn_ref   = extract_reference_value(body)
        if amt:
            desc = narration or f"Axis ••{last4} {direction.title()}"
            return ParsedEmail(
                amount=amt, txn_type=TxnType.standard, direction=direction,
                txn_date=dt, account_last4=last4, account_kind="savings",
                bank="axis", merchant=None, txn_ref=txn_ref,
                description_raw=desc,
            )

    # NEFT/RTGS credit/debit (sender may be AxisBank.Alerts@axis.bank.in)
    # "Your NEFT Txn. with Ref. no AXOMB... for Rs. 10000.00 has been credited/debited"
    m = re.search(
        r"NEFT\s+Txn\.?\s+with\s+Ref\.\s+no\s+(\S+)\s+for\s+Rs\.?\s*([\d,]+(?:\.\d+)?)"
        r"\s+has\s+been\s+(credited|debited)",
        body, re.I
    )
    if m:
        txn_ref_raw = m.group(1)
        amt = _parse_amount(m.group(2))
        direction = "credit" if m.group(3).lower() == "credited" else "debit"
        if amt:
            # last4 from "Account Number: XX0129" or "beneficiary" — try body
            m_acct = re.search(r"Account\s+Number\s*[:\-]\s*XX(\d{4})", body, re.I)
            # NEFT emails don't always carry the sender's own account; fall back to subject
            if not m_acct:
                m_acct = re.search(r"XX(\d{4})", subject)
            # No digits anywhere (e.g. a pure "credited to beneficiary" notice) — still
            # parse it (amount/direction/ref are real and worth recording for the
            # activity log) but mark the account with a sentinel that can never resolve
            # to a real holding and must be excluded from "unknown account" suggestions
            # (see NO_ACCOUNT_SENTINEL usage in api/routes/v1/ingest.py::unknown_accounts).
            last4 = m_acct.group(1) if m_acct else NO_ACCOUNT_SENTINEL
            # kind: NEFT to/from savings
            m_date = re.search(r"on\s+([A-Za-z]+\s+\d{1,2},?\s+\d{4})", body, re.I)
            dt = _parse_date(m_date.group(1) if m_date else "", received_at)
            txn_ref = extract_reference_value(txn_ref_raw) or extract_reference_value(body)
            desc = f"NEFT {direction.title()} - Ref: {txn_ref or txn_ref_raw}"
            return ParsedEmail(
                amount=amt, txn_type=TxnType.standard, direction=direction,
                txn_date=dt, account_last4=last4, account_kind="savings",
                bank="axis", merchant=None, txn_ref=txn_ref,
                description_raw=desc,
            )

    # Internal Fund Transfer (dividend/interest payouts routed to the account):
    #   "06-07-2026 Dear Sir/Madam, We wish to inform you, ROHAN VERMA, that Internal
    #    Fund Transfer for your A/c no. XX0129 for an amount of INR 56.00 has been
    #    initiated with transaction reference no. IFT26187006103. For further
    #    clarification regarding this transaction, please contact the concerned
    #    officials at TATA STEEL LTD DIVIDEND ACCOUNT 2026."
    # Always a credit — this message shape only ever informs the account holder
    # that money is inbound (dividends, interest, refunds), never outbound.
    m = re.search(
        r"Internal Fund Transfer for your A/c no\. XX(\d{4}) for an amount of "
        r"INR\s+([\d,]+(?:\.\d+)?)\s+has been initiated with transaction reference no\.\s+(\S+?)\.",
        body, re.I,
    )
    if m:
        last4 = m.group(1)
        amt = _parse_amount(m.group(2))
        if amt:
            merchant = None
            m_src = re.search(r"contact the concerned officials at\s+(.+?)\.\s+Please note", body, re.I)
            if m_src:
                merchant = m_src.group(1).strip()
            txn_ref = extract_reference_value(m.group(3)) or extract_reference_value(body)
            desc = f"{merchant or 'Internal Fund Transfer'} - Axis ••{last4}"
            if txn_ref:
                desc = f"{desc} - Ref: {txn_ref}"
            return ParsedEmail(
                amount=amt, txn_type=TxnType.standard, direction="credit",
                txn_date=_parse_date(body, received_at), account_last4=last4, account_kind="savings",
                bank="axis", merchant=merchant, txn_ref=txn_ref,
                description_raw=desc,
            )

    return None


def _parse_icici(body: str, subject: str, received_at: datetime) -> ParsedEmail | None:
    """
    ICICI Bank alert emails.

    CC purchase (debit):
      Subject: "Transaction alert for your ICICI Bank Credit Card"
      Body:    "Your ICICI Bank Credit Card XX5008 has been used for a transaction
                of INR 631.00 on Jun 06, 2026 at 08:38:51. Info: AMAZON PAY IN E COMMERCE."

    CC payment received:
      Subject: "Payment received on your ICICI Bank Credit Card."
      Body:    "We have received payment of INR 18424.00 on your ICICI Bank Credit
                Card account 4315 XXXX XXXX 5008 on 07-Jun-2026."
    """
    # CC purchase: "Your ICICI Bank Credit Card XX{last4} has been used for a
    #  transaction of INR {amt} on {date}. Info: {merchant}."
    m = re.search(
        r"ICICI\s+Bank\s+Credit\s+Card\s+XX(\d{4})\s+has\s+been\s+used\s+for\s+a\s+transaction\s+of\s+"
        r"INR\s+([\d,]+(?:\.\d+)?)\s+on\s+([A-Za-z]+ \d{1,2},?\s*\d{4})",
        body, re.I | re.S
    )
    if m:
        last4   = m.group(1)
        amt     = _parse_amount(m.group(2))
        dt      = _parse_date(m.group(3), received_at)
        merchant = None
        m_merch = re.search(r"\bInfo\s*:\s*([^<\r\n]{2,80}?)(?:\.(?:\s|\Z)|<|\Z)", body, re.I | re.S)
        if m_merch:
            merchant = m_merch.group(1).strip()
        txn_ref = extract_reference_value(body)
        if amt:
            desc = f"{merchant} - ICICI CC ••{last4}" if merchant else f"ICICI CC ••{last4} Spend"
            if txn_ref:
                desc = f"{desc} - Ref: {txn_ref}"
            return ParsedEmail(
                amount=amt, txn_type=TxnType.standard, direction="debit",
                txn_date=dt, account_last4=last4, account_kind="cc",
                bank="icici", merchant=merchant, txn_ref=txn_ref,
                description_raw=desc,
            )

    # CC purchase in foreign currency (forex swipe) — the amount is USD with no
    # INR-converted figure anywhere in the email (ICICI never sends one for this
    # alert type). amount is 0 like the YES forex alerts: the USD figure goes in
    # fx_currency/fx_amount (it used to be stored as `amount`, which put a
    # non-INR number into every INR sum), and the statement settles the INR.
    m = re.search(
        r"ICICI\s+Bank\s+Credit\s+Card\s+XX(\d{4})\s+has\s+been\s+used\s+for\s+a\s+transaction\s+of\s+"
        r"USD\s+([\d,]+(?:\.\d+)?)\s+on\s+([A-Za-z]+ \d{1,2},?\s*\d{4})",
        body, re.I | re.S
    )
    if m:
        last4   = m.group(1)
        amt     = _parse_amount(m.group(2))
        dt      = _parse_date(m.group(3), received_at)
        raw_merch = None
        m_merch = re.search(r"\bInfo\s*:\s*([^<\r\n]{2,80}?)(?:\.(?:\s|\Z)|<|\Z)", body, re.I | re.S)
        if m_merch:
            raw_merch = m_merch.group(1).strip()
        merchant = f"[USD] {raw_merch}" if raw_merch else "[USD]"
        txn_ref = extract_reference_value(body)
        if amt:
            desc = f"[USD {m.group(2).replace(',', '').strip()}] {raw_merch or 'Forex Spend'} - ICICI CC ••{last4}"
            return ParsedEmail(
                amount=Decimal("0.00"), txn_type=TxnType.standard, direction="debit",
                txn_date=dt, account_last4=last4, account_kind="cc",
                bank="icici", merchant=merchant, txn_ref=txn_ref,
                description_raw=desc,
                fx_currency="USD", fx_amount=amt,
            )

    # Standing Instruction — successfully processed (past, real transaction):
    #   "We have successfully processed your payment of INR 499.00 towards
    #    NETFLIX, with Standing Instruction WT72qrGfoA, on 16/07/2026, through
    #    your ICICI Bank Credit Card 5008."
    # txn_ref intentionally omitted: the Standing Instruction id is a recurring
    # mandate id (same value every month for the same subscription), not a
    # per-transaction ref — using it would collapse every month's payment into
    # one row via Tier-0 dedup. Falls back to Tier-1 (account+amount+date) instead,
    # same reasoning as NACH UMRNs (see parsers/reference.py::_NON_UNIQUE_REF_TYPES).
    m = re.search(
        r"successfully\s+processed\s+your\s+payment\s+of\s+INR\s+([\d,]+(?:\.\d+)?)\s+towards\s+"
        r"(.+?),\s+with\s+Standing\s+Instruction\s+\S+,\s+on\s+([\d/]+),\s+through\s+your\s+"
        r"ICICI\s+Bank\s+Credit\s+Card\s+(\d{4})",
        body, re.I
    )
    if m:
        amt      = _parse_amount(m.group(1))
        merchant = m.group(2).strip()
        dt       = _parse_date(m.group(3), received_at)
        last4    = m.group(4)
        if amt:
            return ParsedEmail(
                amount=amt, txn_type=TxnType.standard, direction="debit",
                txn_date=dt, account_last4=last4, account_kind="cc",
                bank="icici", merchant=merchant, txn_ref=None,
                description_raw=f"{merchant} (Standing Instruction) - ICICI CC ••{last4}",
            )

    # Standing Instruction — upcoming/not-yet-processed notice. Skip: this is a
    # forward-looking reminder ("is due on ... and will be debited"), not a real
    # transaction yet. The "successfully processed" pattern above is the actual
    # event once it happens.
    if re.search(r"Standing\s+Instruction\s+\S+\s+is\s+due\s+on\b", body, re.I):
        return None

    # Payment received: "We have received payment of INR {amt} on your ICICI Bank
    #   Credit Card account 4315 XXXX XXXX {last4} on {date}."
    m = re.search(
        r"received\s+payment\s+of\s+INR\s+([\d,]+(?:\.\d+)?)\s+on\s+your\s+ICICI\s+Bank\s+Credit\s+Card"
        r"\s+account\s+[\dX ]+?(\d{4})\s+on\s+([\d\-A-Za-z]+)",
        body, re.I | re.S
    )
    if m:
        amt   = _parse_amount(m.group(1))
        last4 = m.group(2)
        dt    = _parse_date(m.group(3), received_at)
        txn_ref = extract_reference_value(body)
        if amt:
            desc = f"Payment received - ICICI CC ••{last4}"
            if txn_ref:
                desc = f"{desc} - Ref: {txn_ref}"
            return ParsedEmail(
                amount=amt, txn_type=TxnType.cc_payment, direction="credit",
                txn_date=dt, account_last4=last4, account_kind="cc",
                bank="icici", merchant=None, txn_ref=txn_ref,
                description_raw=desc,
            )

    return None


# ── YES BANK ──────────────────────────────────────────────────────────────────

def _parse_yes(body: str, subject: str, received_at: datetime) -> ParsedEmail | None:
    # 1. CC spend alert (INR or Forex) —
    #    "INR 70.00 has been spent on your YES BANK Credit Card ending with 5236 at UPI_AL SABA RESTAURANT on 01-12-2026 at 09:46:11 pm."
    #    "USD 1.36 has been spent on your YES BANK Credit Card ending with 6109 at COMMANDCODE.AI on 04-12-2026 at 07:37:44 am."
    m = re.search(
        r"\b([A-Z]{3})\s+([\d,]+(?:\.\d+)?)\s+has\s+been\s+spent\s+on\s+your\s+YES\s+BANK\s+Credit\s+Card\s+"
        r"ending\s+with\s+(\d{4})\s+at\s+(.+?)\s+on\s+(\d{2}-\d{2}-\d{4})\s+at\s+\d{1,2}:\d{2}(?::\d{2})?\s*(?:am|pm)?",
        body, re.I,
    )
    if m:
        ccy = m.group(1).upper()
        amt_str = m.group(2).replace(",", "").strip()
        fx_amt = _parse_amount(amt_str)
        last4 = m.group(3)
        merchant = m.group(4).strip()
        dt = _parse_date(m.group(5), received_at)
        if fx_amt and fx_amt > 0:
            is_forex = ccy != "INR"
            txn_ref = extract_reference_value(body)
            desc = f"[{ccy} {amt_str}] {merchant} - YES BANK CC ••{last4}" if is_forex else f"{merchant} - YES BANK CC ••{last4}"
            if txn_ref:
                desc = f"{desc} - Ref: {txn_ref}"
            return ParsedEmail(
                amount=Decimal("0.00") if is_forex else fx_amt,
                txn_type=TxnType.standard,
                direction="debit",
                txn_date=dt,
                account_last4=last4,
                account_kind="cc",
                bank="yes",
                merchant=merchant,
                txn_ref=txn_ref,
                description_raw=desc,
                fx_currency=ccy if is_forex else None,
                fx_amount=fx_amt if is_forex else None,
            )

    # 2. CC payment received —
    m = re.search(
        r"payment\s+of\s+(?:Rs\.?|INR)\s*([\d,]+(?:\.\d+)?)\s+(?:is\s+)?received\s+towards\s+your\s+YES\s+BANK\s+Credit\s+Card\s+ending\s+(?:with\s+)?(\d{4})",
        body, re.I,
    )
    if m:
        amt = _parse_amount(m.group(1))
        if amt and amt > 0:
            last4 = m.group(2)
            txn_ref = extract_reference_value(body)
            desc = f"Payment received - YES BANK CC ••{last4}"
            if txn_ref:
                desc = f"{desc} - Ref: {txn_ref}"
            return ParsedEmail(
                amount=amt,
                txn_type=TxnType.cc_payment,
                direction="credit",
                txn_date=received_at.date(),
                account_last4=last4,
                account_kind="cc",
                bank="yes",
                merchant=None,
                txn_ref=txn_ref,
                description_raw=desc,
            )

    return None


# ── Email classifier — is this a transaction alert at all? ────────────────────

_TXN_SUBJECT_PATS = [
    re.compile(r"\bINR\s+[\d,]+(?:\.\d+)?\s+(spent|debited|credited)\b", re.I),
    re.compile(r"\b[A-Z]{3}\s+[\d,]+(?:\.\d+)?\s+has\s+been\s+(?:spent|debited|credited)\b", re.I),
    re.compile(r"\bYES\s+BANK\s*-\s*Transaction\s+Alert\b", re.I),
    re.compile(r"\bUPI\s+txn\b", re.I),
    re.compile(r"\bNEFT.RTGS\s+transaction\b", re.I),
    re.compile(r"\bdebited\s+from\s+your\b", re.I),
    re.compile(r"\bcredited\s+to\s+your\b", re.I),
    re.compile(r"\btransaction\s+alert\s+for\b", re.I),
    re.compile(r"\bpayment\s+received\s+on\s+your\b", re.I),
    re.compile(r"\bhas\s+been\s+(debited|credited)\s+with\b", re.I),
    re.compile(r"\b(debit|credit)\s+transaction\s+alert\b", re.I),
    re.compile(r"\bstanding\s+instruction\b", re.I),
    re.compile(r"\baccount\s+update\s+for\s+your\b", re.I),
    re.compile(r"\bNew\s+Deposit\s+Alert\b", re.I),
    re.compile(r"\breceived\s+a\s+credit\s+in\s+your\b", re.I),
    re.compile(r"\bInternal\s+Fund\s+Transfer\b.*?\binitiated\b", re.I),
    re.compile(r"\bYour\s+payment\s+of\b.*?\bwas\s+successful\b", re.I),
    re.compile(r"\bYour\s+cashback\s+of\b", re.I),
    re.compile(r"\bPayment\s+update\s+on\s+your\s+Federal\s+Bank\s+One\s+credit\s+card\b", re.I),
]

def _is_txn_email(subject: str, body: str) -> bool:
    for pat in _TXN_SUBJECT_PATS:
        if pat.search(subject) or pat.search(body[:2000]):
            return True
    return False


# ── Public API ────────────────────────────────────────────────────────────────

def parse_email_raw(raw_bytes: bytes, sender: str, subject: str, received_at: datetime) -> ParsedEmail | None:
    """
    Parse a bank transaction alert email from raw RFC822 bytes.
    Returns ParsedEmail on success, None if not a parseable transaction.
    """
    body = extract_email_body(raw_bytes)
    return _parse_from_parts(body, sender, subject, received_at)


def parse_email(body: str, sender: str, subject: str, received_at: datetime) -> ParsedEmail | None:
    """
    Parse a bank transaction alert email from a pre-extracted plain-text body.
    Use parse_email_raw() when you have the full RFC822 bytes.
    """
    return _parse_from_parts(body, sender, subject, received_at)


def _parse_from_parts(body: str, sender: str, subject: str, received_at: datetime) -> ParsedEmail | None:
    if not _is_txn_email(subject, body):
        return None

    bank = _bank_from_sender(sender)
    if bank == "hdfc":
        return _parse_hdfc(body, subject, received_at)
    if bank == "axis":
        return _parse_axis(body, subject, received_at)
    if bank == "icici":
        return _parse_icici(body, subject, received_at)
    if bank == "yes":
        return _parse_yes(body, subject, received_at)
    if bank == "amazon":
        return _parse_amazonpay(body, subject, received_at)
    if bank == "federal":
        return _parse_federal_onecard(body, subject, received_at)
    return None


def _parse_federal_onecard(body: str, subject: str, received_at: datetime) -> ParsedEmail | None:
    """
    Federal Bank OneCard transaction email:
      Subject: "Payment update on your Federal Bank One credit card"
      Body:    "Your Federal Bank One Credit Card ending in 3290 was used to make a payment.
                Amount: INR 267.00 Merchant: PAYU PAYMENTS PVT LTD Date: 14/12/2026 Time: 16:35:17"
    """
    m = re.search(
        r"Card\s+ending\s+in\s+(\d{4})\s+was\s+used\s+to\s+make\s+a\s+payment\.\s*"
        r"Amount:\s*INR\s+([\d,]+(?:\.\d+)?)\s*"
        r"Merchant:\s*(.+?)\s*"
        r"Date:\s*(\d{2}/\d{2}/\d{4})",
        body, re.I,
    )
    if not m:
        return None
    amt = _parse_amount(m.group(2))
    if not amt:
        return None
    try:
        txn_date = datetime.strptime(m.group(4), "%d/%m/%Y").date()
    except ValueError:
        txn_date = received_at.date()
    merchant = m.group(3).strip()
    return ParsedEmail(
        amount=amt,
        txn_type=TxnType.standard,
        direction="debit",
        txn_date=txn_date,
        account_last4=m.group(1),
        account_kind="cc",
        bank="federal",
        merchant=merchant,
        txn_ref=None,
        description_raw=body or subject,
    )


def _parse_amazonpay(body: str, subject: str, received_at: datetime) -> ParsedEmail | None:
    """
    Amazon Pay merchant checkout payment (paid using Amazon Pay balance):
      Subject: "Your payment of ₹ 423.0 to SWIGGY was successful"
      Body:    "Hi Customer, Your payment to SWIGGY is Approved. Amount: ₹423.0 Payment date: ..."
    """
    m_cashback = re.search(
        r"Your\s+cashback\s+of\s*₹?\s*([\d,]+(?:\.\d+)?)\s+is\s+here",
        subject, re.I,
    ) or re.search(
        r"Here[’']?s\s*₹?\s*([\d,]+(?:\.\d+)?)\s+cashback",
        body, re.I,
    )
    if m_cashback:
        amt = _parse_amount(m_cashback.group(1))
        if not amt:
            return None
        return ParsedEmail(
            amount=amt,
            txn_type=TxnType.standard,
            direction="credit",
            txn_date=received_at.date(),
            account_last4="",
            account_kind="wallet",
            bank="amazon",
            merchant="Amazon Pay Cashback",
            txn_ref=None,
            description_raw=body or subject,
        )

    m_subj = re.search(
        r"Your\s+payment\s+of\s*₹?\s*([\d,]+(?:\.\d+)?)\s+to\s+(.+?)\s+was\s+successful",
        subject, re.I,
    )
    m_body = re.search(
        r"Your\s+payment\s+to\s+(.+?)\s+is\s+Approved\.\s*Amount:\s*₹?\s*([\d,]+(?:\.\d+)?)",
        body, re.I,
    )
    if m_subj:
        amt = _parse_amount(m_subj.group(1))
        merchant = m_subj.group(2).strip()
    elif m_body:
        merchant = m_body.group(1).strip()
        amt = _parse_amount(m_body.group(2))
    else:
        return None
    if not amt:
        return None
    return ParsedEmail(
        amount=amt,
        txn_type=TxnType.standard,
        direction="debit",
        txn_date=received_at.date(),
        account_last4="",
        account_kind="wallet",
        bank="amazon",
        merchant=merchant,
        txn_ref=None,
        description_raw=body or subject,
    )


def parse_balance_email(raw_bytes: bytes, sender: str, subject: str, received_at: datetime) -> BalanceSnapshot | None:
    """
    Parse a balance-only account update email (no transaction) into BalanceSnapshot.
    Example (HDFC):
      Subject: "View: Account update for your HDFC Bank A/c"
      Body:    "The available balance in your account ending XX6816 is Rs. INR 16,119.56 as of 10-DEC-26."
    """
    if _bank_from_sender(sender) != "hdfc":
        return None
    if "account update" not in (subject or "").lower():
        return None
    body = extract_email_body(raw_bytes)
    m = re.search(
        r"available\s+balance\s+in\s+your\s+account\s+ending\s+XX(\d{4})\s+"
        r"is\s+Rs\.?\s*INR\s+([\d,]+(?:\.\d+)?)\s+as\s+of\s+(\d{2}-[A-Z]{3}-\d{2})",
        body, re.I,
    )
    if not m:
        return None
    bal = _parse_amount(m.group(2))
    if bal is None:
        return None
    try:
        as_of = datetime.strptime(m.group(3), "%d-%b-%y").date()
    except ValueError:
        as_of = received_at.date()
    return BalanceSnapshot(
        bank="hdfc",
        account_last4=m.group(1),
        as_of_date=as_of,
        balance=bal,
        account_kind="savings",
    )


_AXIS_CC_STMT_EMAIL_RE = re.compile(
    r"Total\s+Amount\s+Due\s+INR\s+"
    r"Minimum\s+Amount\s+Due\s*\(INR\)\s+"
    r"Payment\s+Due\s+Date\s*\(DD-MM-YYYY\)\s+"
    r"([\d,]+(?:\.\d+)?)\s+Dr\s+"
    r"([\d,]+(?:\.\d+)?)\s+Dr\s+"
    r"(\d{2}[/-]\d{2}[/-]\d{4})",
    re.IGNORECASE,
)
_AXIS_STMT_CARD_SUFFIX_RE = re.compile(r"(?:ending\s+XX|XX)(\d{2,4})\b", re.IGNORECASE)


def parse_axis_cc_statement_email(body: str, subject: str) -> StatementSummary | None:
    """
    Backup parser for Axis Bank CC statement notification email bodies.
    Extracts Total Amount Due, Minimum Amount Due, and Payment Due Date when
    the PDF attachment is missing, locked, or fails to parse.
    """
    m = _AXIS_CC_STMT_EMAIL_RE.search(body)
    if not m:
        return None
    try:
        total = Decimal(m.group(1).replace(",", ""))
        min_due = Decimal(m.group(2).replace(",", ""))
    except InvalidOperation:
        return None

    raw_due = m.group(3).replace("-", "/")
    try:
        due_date = datetime.strptime(raw_due, "%d/%m/%Y").date()
    except ValueError:
        return None

    cm = _AXIS_STMT_CARD_SUFFIX_RE.search(subject)
    suffix = cm.group(1) if cm else None
    return StatementSummary(
        total_due=total,
        min_due=min_due,
        due_date=due_date,
        statement_period="",
        last4=suffix,
    )
