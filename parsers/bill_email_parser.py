"""
Bill notification email parsers — Amazon Pay (Bharat Connect/BBPS) utility
bill reminders + payment confirmations, and Airtel's own Wi-Fi/Mobile bill
emails.

These are HTML-body *notifications*, not bank transaction alerts
(parsers/email_parser.py) and not statement attachments (statement_ingest.py)
— there's no attachment to parse, the bill/payment data lives in the HTML
body's tables.

IMPORTANT: callers must extract the text/html MIME part specifically
(extract_html_body below), never fall back to text/plain the way
parsers/email_parser.py's extract_email_body does. Confirmed on real Amazon
Pay emails: the text/plain alternative part is a stale, wrong template
("We are sorry that your Electricity bill payment ... has failed") reused
verbatim regardless of the email's actual utility/status — seen on a
genuinely successful Gas payment confirmation. Only the HTML part is
trustworthy.
"""

from __future__ import annotations

import email as _email
import email.policy
import html as _html
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from parsers.base import StatementSummary

logger = logging.getLogger(__name__)


@dataclass
class BillNotice:
    """A parsed bill reminder or payment confirmation, ready for bills.py to act on."""

    event: str              # "reminder" | "paid"
    category: str            # "electricity" | "gas" | "wifi" | "mobile"
    biller_name: str
    account_ref: str         # subscriber/account/CA/customer id, or Airtel's connection id —
                              # the join key between a reminder and its later payment confirmation
    amount: Decimal
    due_date: date | None    # set for event="reminder"
    paid_at: date | None     # set for event="paid"
    order_ref: str | None = None
    bbps_ref: str | None = None
    operator_ref: str | None = None


def extract_html_body(raw: bytes) -> str:
    """
    Return the text/html MIME part only — never text/plain. See module
    docstring for why: these senders' plaintext alternative is unreliable.
    """
    try:
        msg = _email.message_from_bytes(raw, policy=email.policy.default)
        for part in msg.walk():
            if "attachment" in (part.get("Content-Disposition") or ""):
                continue
            if part.get_content_type() == "text/html":
                payload = part.get_payload(decode=True)
                if payload:
                    charset = part.get_content_charset("utf-8") or "utf-8"
                    return payload.decode(charset, errors="replace")
    except Exception:
        logger.debug("bill_email_parser: html body extraction failed", exc_info=True)
    return ""


def _strip_style_script(html: str) -> str:
    html = re.sub(r"<style[^>]*>.*?</style>", "", html, flags=re.I | re.S)
    html = re.sub(r"<script[^>]*>.*?</script>", "", html, flags=re.I | re.S)
    return html


def _plain_text(html: str) -> str:
    """Whole-document text with tags stripped — for matching prose (intro sentences)."""
    html = _strip_style_script(html)
    html = re.sub(r"<br\s*/?>", " ", html, flags=re.I)
    html = re.sub(r"<[^>]+>", " ", html)
    text = _html.unescape(html)
    return re.sub(r"\s+", " ", text).strip()


_CELL_RE = re.compile(r"<t[dh][^>]*>(.*?)</t[dh]>", re.IGNORECASE | re.DOTALL)


def _flat_cells(html: str) -> list[str]:
    """
    Ordered list of every <td>/<th> cell's text content, flattened across
    nesting depth.

    Amazon Pay's templates nest a small table (biller icon + name) inside one
    outer <td>. Splitting on <tr> boundaries to group "rows" scrambles that —
    the icon/name/amount would land on three different apparent rows.

    Matching non-greedily on <td>...</td> pairs sidesteps nesting without
    needing a tag-depth stack: for a nested cell like
    `<td><table><tr><td><img/></td><td><b>NAME</b></td></tr></table></td>`,
    the first match (starting at the outer <td>) stops at the *first*
    </td> it finds — which is the inner icon cell's own closing tag — so it
    correctly captures just that inner cell's (empty) content. The scan then
    resumes right after that </td> and finds the next <td> (the name cell),
    bounded by its own closing tag, and so on — every leaf cell comes out
    bounded by its own close tag, never bleeding into unrelated trailing
    text the way splitting on opening tags alone would (that bled a cell's
    content forward to wherever the *next* <td> happened to occur, rather
    than stopping where the cell's own markup actually ends).
    """
    html = _strip_style_script(html)
    html = re.sub(r"<br\s*/?>", " ", html, flags=re.I)
    cells: list[str] = []
    for m in _CELL_RE.finditer(html):
        text = re.sub(r"<[^>]+>", " ", m.group(1))
        text = _html.unescape(text)
        text = re.sub(r"\s+", " ", text).strip()
        if text:
            cells.append(text)
    return cells


def _parse_amount(raw: str | None) -> Decimal | None:
    if not raw:
        return None
    m = re.search(r"[\d,]*\d\.?\d*", raw.replace("₹", ""))
    if not m or not m.group(0):
        return None
    try:
        return Decimal(m.group(0).replace(",", ""))
    except InvalidOperation:
        return None


def _parse_date(raw: str | None) -> date | None:
    if not raw:
        return None
    raw = raw.strip()
    for fmt in ("%d %b %Y", "%d %B %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def _parse_ddmmyyyy(raw: str | None) -> date | None:
    """Airtel's `dueDate: 22/12/2026` header — DD/MM/YYYY with a slash."""
    if not raw:
        return None
    m = re.match(r"\s*(\d{1,2})/(\d{1,2})/(\d{4})", raw.strip())
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def _value_after(cells: list[str], label: str) -> str | None:
    label_l = label.lower()
    for idx, c in enumerate(cells):
        if c.lower() == label_l and idx + 1 < len(cells):
            return cells[idx + 1]
    return None


# ── Amazon Pay (Bharat Connect / BBPS) ──────────────────────────────────────

# Only categories confirmed from real samples so far. Amazon Pay routes many
# more bill types through this same template family (broadband/DTH/postpaid
# recharge are plausible given the shared "HFC" URL namespace) — add here
# once seen for real, don't guess the label text ahead of a sample.
_CATEGORY_ALIASES = {
    "electricity": "electricity",
    "gas": "gas",
}

# Reminder intro: "Your {category} bill payment is due on {date}" or the
# date-less variants "...due tomorrow" / "...due today". The generic subject
# ("Payment Reminder") never names the category — this sentence is the only
# place it appears, alongside the "Amazon Pay ICICI Bank Credit Card" bill
# reminder (multi-word, deliberately not in _CATEGORY_ALIASES — that bill is
# already tracked via the CC statement pipeline).
_REMINDER_INTRO_RE = re.compile(
    r"Your\s+(.+?)\s+bill payment is\s+due\s+(?:on\s+(\d{1,2}\s+\w+\s+\d{4})|(tomorrow|today))",
    re.IGNORECASE,
)

# Result subject: "Your Electricity bill payment for Rs.10894.00 is successful"
# (a "has failed" variant is implied by Amazon's own fallback plaintext
# template but not yet confirmed from a real failed-payment sample).
_RESULT_SUBJECT_RE = re.compile(
    r"Your\s+(\w+)\s+bill payment for Rs\.[\d,.]+\s+(is successful|has failed)",
    re.IGNORECASE,
)


def parse_amazonpay_bill_email(html: str, subject: str, msg_date: date) -> BillNotice | None:
    """
    Parse an Amazon Pay bill reminder or payment-result email. Returns None
    for anything else this sender emits (P2M merchant payments, flight/hotel
    confirmations, cashback, reward points, an unrecognized bill category, or
    a failed payment attempt — a failed attempt doesn't change the bill's
    state, it stays open same as before).
    """
    m = _RESULT_SUBJECT_RE.search(subject)
    if m:
        return _parse_result(html, category_raw=m.group(1), succeeded="successful" in m.group(2).lower())
    return _parse_reminder(html, msg_date)


def _parse_reminder(html: str, msg_date: date) -> BillNotice | None:
    text = _plain_text(html)
    m = _REMINDER_INTRO_RE.search(text)
    if not m:
        return None
    category = _CATEGORY_ALIASES.get(m.group(1).strip().lower())
    if category is None:
        return None

    if m.group(2):
        due_date = _parse_date(m.group(2))
    else:
        relative = (m.group(3) or "").lower()
        due_date = msg_date + (timedelta(days=1) if relative == "tomorrow" else timedelta(days=0))
    if due_date is None:
        return None

    cells = _flat_cells(html)
    try:
        i = cells.index("Due for")
    except ValueError:
        return None
    # cells[i]="Due for", [i+1]="Amount" (header row) — [i+2]=biller name,
    # [i+3]=amount, [i+4]=account-id label (wording varies per biller:
    # "Account Number" / "CA Number" / "Customer ID"), [i+5]=account-id value.
    if len(cells) < i + 6:
        return None
    biller_name = cells[i + 2]
    amount = _parse_amount(cells[i + 3])
    account_ref = cells[i + 5]
    if amount is None or not account_ref:
        return None

    return BillNotice(
        event="reminder", category=category, biller_name=biller_name,
        account_ref=account_ref, amount=amount, due_date=due_date, paid_at=None,
    )


def _parse_result(html: str, *, category_raw: str, succeeded: bool) -> BillNotice | None:
    if not succeeded:
        return None
    category = _CATEGORY_ALIASES.get(category_raw.strip().lower())
    if category is None:
        return None

    cells = _flat_cells(html)
    try:
        i = cells.index("Paid to")
    except ValueError:
        return None
    biller_name = cells[i + 1] if len(cells) > i + 1 else None
    if not biller_name:
        return None

    subscriber_id = _value_after(cells, "Subscriber Id")
    amount = _parse_amount(_value_after(cells, "Paid Amount"))
    order_ref = _value_after(cells, "Order Id")
    bbps_ref = _value_after(cells, "Bharat Connect Reference Number")
    operator_ref = _value_after(cells, "Operator Reference Number")
    paid_at = _parse_date(_value_after(cells, "Order date"))

    if amount is None or not subscriber_id or paid_at is None:
        return None

    return BillNotice(
        event="paid", category=category, biller_name=biller_name,
        account_ref=subscriber_id, amount=amount, due_date=None, paid_at=paid_at,
        order_ref=order_ref, bbps_ref=bbps_ref, operator_ref=operator_ref,
    )


# ── Airtel (direct, not via Amazon Pay) ──────────────────────────────────────

_AIRTEL_BILL_SUBJECT_RE = re.compile(
    r"Bill for your Airtel (Wi-Fi|Mobile)\s+(\S+)\s*-", re.IGNORECASE
)
_AIRTEL_AMOUNT_DUE_RE = re.compile(r"₹\s*([\d,]+\.\d+)\s*Due on\s*(\d{1,2}\s+\w+\s+\d{4})", re.IGNORECASE)


def parse_airtel_bill_email(html: str, subject: str) -> BillNotice | None:
    """
    Parse Airtel's own Wi-Fi/Mobile bill email (ebill@airtel.com — no Amazon
    Pay involved). The connection id in the subject ("01115525064_wifi",
    "88007XXXXX") is used as account_ref rather than the body's separate
    "Account Number" field — simpler to extract reliably and just as stable
    per-connection.
    """
    m = _AIRTEL_BILL_SUBJECT_RE.search(subject)
    if not m:
        return None
    category = "wifi" if m.group(1).lower() == "wi-fi" else "mobile"
    account_ref = m.group(2)

    text = _plain_text(html)
    dm = _AIRTEL_AMOUNT_DUE_RE.search(text)
    if not dm:
        return None
    amount = _parse_amount(dm.group(1))
    due_date = _parse_date(dm.group(2))
    if amount is None or due_date is None:
        return None

    return BillNotice(
        event="reminder", category=category, biller_name=f"Airtel {m.group(1)}",
        account_ref=account_ref, amount=amount, due_date=due_date, paid_at=None,
    )


_AIRTEL_RECEIPT_RE = re.compile(r"received a payment of Rs\s*([\d,]+\.\d+)", re.IGNORECASE)


def parse_airtel_receipt_amount(html: str) -> Decimal | None:
    """
    Airtel's payment-receipt email (update@airtel.com) carries no account
    reference at all, only an amount — reconciliation for these has to fall
    back to the existing amount+date sweep against open Airtel bills rather
    than a direct account-ref match.
    """
    text = _plain_text(html)
    m = _AIRTEL_RECEIPT_RE.search(text)
    return _parse_amount(m.group(1)) if m else None


# ── Airtel Black (bundled mobile + broadband plan) ────────────────────────────
#
# Subject: "Bill for your Airtel Black account - Dec'26"
# The multipart container carries custom headers with the identity:
#   homesId: 10101021655236
#   dueDate: 22/12/2026
#   eventType: bundling_email
# Body text: "Bill Amount: Rs. 1296.82 (incl. tax) | Due By: 22-Dec-2026"
# plus a plan-rental breakdown. The headers carry no amount, so the amount
# always comes from the body.

_AIRTEL_BLACK_SUBJECT_RE = re.compile(r"Bill for your Airtel Black account", re.IGNORECASE)
_AIRTEL_BLACK_AMOUNT_RE = re.compile(
    r"(?:Total amount payable|Bill Amount)\s*[:\-]?\s*(?:₹|Rs\.?)?\s*([\d,]+(?:\.\d+)?)",
    re.IGNORECASE,
)
_AIRTEL_BLACK_DUE_BODY_RE = re.compile(
    r"Due\s*(?:Date|By)\s*[:\-]?\s*(\d{1,2}[ -]\w{3}[ -]\d{4})", re.IGNORECASE
)
_ACCOUNT_NUMBER_RE = re.compile(
    r"(?:Account(?:\s*Number)?|Connection\s*(?:Id|ID)|black bill for)\D*?(\d{8,})",
    re.IGNORECASE,
)


def parse_airtel_black_bill_email(
    html: str,
    subject: str,
    *,
    due_date_header: str | None = None,
    homes_id_header: str | None = None,
) -> BillNotice | None:
    """
    Airtel's bundled "Airtel Black" bill (mobile + broadband on one plan,
    ebill@airtel.com with `eventType: bundling_email`). The connection id
    arrives in the `homesId` header and the due date in `dueDate`; the amount
    is only in the body ("Total amount payable: ₹1,296.82").
    """
    if not _AIRTEL_BLACK_SUBJECT_RE.search(subject or ""):
        return None

    text = _plain_text(html)
    account_ref = (homes_id_header or "").strip()
    if not account_ref:
        am = _ACCOUNT_NUMBER_RE.search(text)
        account_ref = am.group(1) if am else ""
    if not account_ref:
        return None

    am = _AIRTEL_BLACK_AMOUNT_RE.search(text)
    amount = _parse_amount(am.group(1)) if am else None
    if amount is None:
        return None

    due_date = _parse_ddmmyyyy(due_date_header)
    if due_date is None:
        dm = _AIRTEL_BLACK_DUE_BODY_RE.search(text)
        if dm:
            due_date = _parse_date(dm.group(1).replace("-", " "))  # "22 Dec 2026"
    if due_date is None:
        return None

    return BillNotice(
        event="reminder", category="wifi", biller_name="Airtel Black",
        account_ref=account_ref, amount=amount, due_date=due_date, paid_at=None,
    )


# ── OneCard (getonecard.app) — third-party bill aggregator ────────────────────
#
# Subject: "🚨 Southern Power Distribution Company of Telangana Limited Bill Due Soon"
# Body:    "Your {Biller} ELECTRICITY bill for 100336972 is due in just a few
#           days. Please review the details below."
#          "Total amount due: ₹240.0"
#          "Due date: 2026-12-15"

_ONECARD_SUBJECT_RE = re.compile(r"Bill Due Soon", re.IGNORECASE)
_ONECARD_BILL_RE = re.compile(
    r"Your\s+(.+?)\s+(ELECTRICITY)\s+bill\s+for\s+(\S+?)\s+is\s+due",
    re.IGNORECASE,
)
_ONECARD_AMOUNT_RE = re.compile(r"Total amount due:\s*₹?\s*([\d,]+(?:\.\d+)?)", re.IGNORECASE)
_ONECARD_DUE_RE = re.compile(r"Due date:\s*(\d{4}-\d{2}-\d{2})", re.IGNORECASE)

# Only categories confirmed from a real sample; values mirror the Amazon Pay
# path's `_CATEGORY_ALIASES`. Anything else returns None until seen for real.
_ONECARD_CATEGORY_MAP = {"electricity": "electricity"}


def parse_onecard_bill_email(html: str, subject: str) -> BillNotice | None:
    """
    OneCard (One Credit Card) sends BBPS bill reminders for the utility bills
    its app tracks — a third-party aggregator's view of the same DISCOM bills.
    The biller name is the DISCOM's full legal name and the account ref is the
    service/connection number (upsert_bill's `••<ref>` consolidation key).
    """
    if not _ONECARD_SUBJECT_RE.search(subject or ""):
        return None
    text = _plain_text(html)
    bm = _ONECARD_BILL_RE.search(text)
    if not bm:
        return None
    category = _ONECARD_CATEGORY_MAP.get(bm.group(2).strip().lower())
    if category is None:
        return None
    account_ref = bm.group(3).strip(" .,")
    if not account_ref:
        return None

    am = _ONECARD_AMOUNT_RE.search(text)
    amount = _parse_amount(am.group(1)) if am else None
    dm = _ONECARD_DUE_RE.search(text)
    due_date = _parse_date(dm.group(1)) if dm else None
    if amount is None or due_date is None:
        return None

    return BillNotice(
        event="reminder", category=category, biller_name=bm.group(1).strip(),
        account_ref=account_ref, amount=amount, due_date=due_date, paid_at=None,
    )


_ONECARD_STMT_TOTAL_RE = re.compile(r"Total\s+amount\s+due\s*₹?\s*([\d,]+\.\d{2})", re.IGNORECASE)
_ONECARD_STMT_MIN_RE = re.compile(r"Minimum\s+amount\s+due\s*₹?\s*([\d,]+\.\d{2})", re.IGNORECASE)
_ONECARD_STMT_DUE_RE = re.compile(r"Payment\s+due\s+date\s*(\d{1,2}\s+[A-Za-z]{3},?\s+\d{4})", re.IGNORECASE)


def parse_onecard_statement_email(html: str, subject: str) -> StatementSummary | None:
    """Parse Federal Bank OneCard monthly statement HTML email (no PDF attached)."""
    if "one credit card statement" not in (subject or "").lower():
        return None
    text = _plain_text(html)
    tm = _ONECARD_STMT_TOTAL_RE.search(text)
    dm = _ONECARD_STMT_DUE_RE.search(text)
    if not tm or not dm:
        return None
    total = _parse_amount(tm.group(1))
    due_date = _parse_date(dm.group(1).replace(",", ""))
    if total is None or due_date is None:
        return None
    mm = _ONECARD_STMT_MIN_RE.search(text)
    min_due = _parse_amount(mm.group(1)) if mm else None
    return StatementSummary(
        total_due=total,
        min_due=min_due,
        due_date=due_date,
        statement_period="",
        last4=None,
    )
