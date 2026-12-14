"""
Federal Bank OneCard (One Credit Card) PDF statement parser.

Page 1:
  "Federal Bank One Credit Card Statement (14 Nov 2026 - 13 Dec 2026)"
  "One Credit Card Number" -> "4213-89XX-XXXX-3290"
  "Statement Date" -> "14 Dec 2026"
  "Payment Due Date" -> "31 Dec 2026"
  "Total Amount Due" -> "3,648.81"
  "Minimum Amount Due" -> "182.44"

Page 2+:
  "TRANSACTION HISTORY"
  Columns: Date | Merchant Name | Transaction Type | Reward Points | Amount (Rs.)
  Note: Dates are "DD MMM" without a year (resolved from statement period).
  Forex rows may wrap merchant/fee lines and include a "null <orig_amt>"
  token under Amount (Rs.) — the INR total is the first amount in the column.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pdfplumber

from parsers.base import BaseParser, ParsedTxn, StatementSummary

_PERIOD_RE = re.compile(
    r"Federal\s+Bank\s+One\s+Credit\s+Card\s+Statement\s*"
    r"\((\d{1,2}\s+[A-Za-z]{3}\s+\d{4})\s*-\s*(\d{1,2}\s+[A-Za-z]{3}\s+\d{4})\)",
    re.IGNORECASE,
)
_CARD_RE = re.compile(r"\b\d{4}-\d{2}XX-XXXX-(\d{4})\b", re.IGNORECASE)
_STMT_DATE_RE = re.compile(r"Statement\s+Date\s+(\d{1,2}\s+[A-Za-z]{3}\s+\d{4})", re.IGNORECASE)
_DUE_DATE_RE = re.compile(r"Payment\s+Due\s+Date\s+(\d{1,2}\s+[A-Za-z]{3}\s+\d{4})", re.IGNORECASE)
_TOTAL_DUE_RE = re.compile(r"Total\s+Amount\s+Due\s+([\d,]+\.\d{2})", re.IGNORECASE)
_MIN_DUE_RE = re.compile(r"Minimum\s+Amount\s+Due\s+(?:Minimum\s+Amount\s+Due\s+)?([\d,]+\.\d{2})", re.IGNORECASE)

_SHORT_DATE_RE = re.compile(r"^(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)$", re.IGNORECASE)
_AMT_RE = re.compile(r"^[\d,]+\.\d{2}$")
_MONTH_MAP = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def _parse_full_date(s: str) -> date | None:
    try:
        return datetime.strptime(s.strip(), "%d %b %Y").date()
    except ValueError:
        return None


def _parse_amount(s: str) -> Decimal | None:
    try:
        return Decimal(s.replace(",", "").strip())
    except InvalidOperation:
        return None


def _resolve_short_date(day_str: str, mon_str: str, period_from: date | None, period_to: date | None) -> date | None:
    day = int(day_str)
    mon = _MONTH_MAP.get(mon_str.lower())
    if mon is None:
        return None
    if period_from and period_to:
        if period_from.year == period_to.year:
            year = period_from.year
        else:
            year = period_from.year if mon >= period_from.month else period_to.year
    elif period_to:
        year = period_to.year
    else:
        year = date.today().year
    try:
        return date(year, mon, day)
    except ValueError:
        return None


def _extract_period(text: str) -> tuple[date | None, date | None]:
    m = _PERIOD_RE.search(text)
    if not m:
        return None, None
    return _parse_full_date(m.group(1)), _parse_full_date(m.group(2))


def _extract_txns_from_page(
    page, period_from: date | None, period_to: date | None,
) -> list[ParsedTxn]:
    words = page.extract_words(use_text_flow=False, keep_blank_chars=False)
    if not words:
        return []

    # Locate the Transaction History column header
    amt_hdr = next((w for w in words if w["text"].startswith("Amount")), None)
    date_hdr = next((w for w in words if w["text"] == "Date"), None)
    merchant_hdr = next((w for w in words if w["text"] == "Merchant"), None)
    type_hdr = next((w for w in words if w["text"] == "Type"), None)
    points_hdr = next((w for w in words if w["text"] == "Points"), None)
    if not amt_hdr or not date_hdr:
        return []

    header_bottom = max(w["bottom"] for w in (amt_hdr, date_hdr, type_hdr, points_hdr) if w)
    amt_x_min = amt_hdr["x0"] - 35
    type_x_min = (type_hdr["x0"] - 20) if type_hdr else (amt_x_min - 180)
    points_x_min = (points_hdr["x0"] - 20) if points_hdr else (amt_x_min - 70)
    date_x_max = (merchant_hdr["x0"] - 3) if merchant_hdr else (date_hdr["x1"] + 15)

    # Stop before IMPORTANT INFORMATION / footer sections
    stop_y = page.height
    for w in words:
        if w["top"] > header_bottom and w["text"] == "IMPORTANT":
            stop_y = min(stop_y, w["top"] - 2)

    body_words = [
        w for w in words
        if w["top"] > header_bottom + 2 and w["bottom"] < stop_y
    ]
    if not body_words:
        return []

    # Group words into visual lines (within 3pt y tolerance)
    body_words.sort(key=lambda w: (round(w["top"] / 3), w["x0"]))
    lines: list[list[dict]] = []
    for w in body_words:
        if lines and abs(w["top"] - lines[-1][0]["top"]) <= 3.5:
            lines[-1].append(w)
        else:
            lines.append([w])

    # Identify anchor lines that carry a "DD MMM" date in the Date column
    anchors: list[tuple[int, date]] = []
    for idx, line in enumerate(lines):
        date_tokens = [w["text"] for w in line if w["x0"] <= date_x_max]
        joined = " ".join(date_tokens).strip()
        m = _SHORT_DATE_RE.match(joined)
        if m:
            dt = _resolve_short_date(m.group(1), m.group(2), period_from, period_to)
            if dt is not None:
                anchors.append((idx, dt))

    if not anchors:
        return []

    # Build row bands around each anchor: include non-date wrapped lines just
    # above the anchor (e.g. "ChatGPT" / "100.17" above "15 Nov") up to the
    # midpoint/previous anchor's trailing lines, and lines below until next anchor.
    try:
        from api.models.transactions import TxnType
    except Exception:
        from enum import Enum
        class TxnType(str, Enum):  # type: ignore[no-redef]
            standard = "standard"
            cc_payment = "cc_payment"
            refund = "refund"

    txns: list[ParsedTxn] = []
    for a_i, (anchor_idx, txn_date) in enumerate(anchors):
        prev_anchor = anchors[a_i - 1][0] if a_i > 0 else -1
        next_anchor = anchors[a_i + 1][0] if a_i + 1 < len(anchors) else len(lines)

        # Look 1 line above anchor if it's an unanchored merchant/amount wrap
        # (and not already claimed as a trailing wrap of the previous anchor)
        start_idx = anchor_idx
        if anchor_idx - 1 > prev_anchor:
            prev_line = lines[anchor_idx - 1]
            # Only pull in if the previous line has a small vertical gap to this anchor
            gap_to_curr = lines[anchor_idx][0]["top"] - prev_line[0]["bottom"]
            gap_to_prev = (
                prev_line[0]["top"] - lines[prev_anchor][0]["bottom"]
                if prev_anchor >= 0 else 999
            )
            if gap_to_curr < gap_to_prev:
                start_idx = anchor_idx - 1

        end_idx = next_anchor
        if a_i + 1 < len(anchors):
            # Don't steal the line immediately above the next anchor if it belongs to next_anchor
            cand = next_anchor - 1
            if cand > anchor_idx:
                gap_to_next = lines[next_anchor][0]["top"] - lines[cand][0]["bottom"]
                gap_to_curr = lines[cand][0]["top"] - lines[anchor_idx][0]["bottom"]
                if gap_to_next < gap_to_curr:
                    end_idx = cand

        row_words = [w for li in range(start_idx, end_idx) for w in lines[li]]
        row_words.sort(key=lambda w: (round(w["top"] / 3), w["x0"]))

        desc_tokens = [
            w["text"] for w in row_words
            if date_x_max < w["x0"] < type_x_min
        ]
        type_tokens = [
            w["text"] for w in row_words
            if type_x_min <= w["x0"] < points_x_min
        ]
        amt_words = [w for w in row_words if w["x0"] >= amt_x_min]

        # Pick the first valid INR amount not preceded by "null" on the same line
        amount: Decimal | None = None
        for idx_w, aw in enumerate(amt_words):
            if _AMT_RE.match(aw["text"]):
                prev_txt = amt_words[idx_w - 1]["text"].lower() if idx_w > 0 else ""
                if prev_txt == "null":
                    continue
                amount = _parse_amount(aw["text"])
                if amount is not None:
                    break

        if amount is None or amount == 0:
            continue

        desc = " ".join(desc_tokens).strip()
        type_str = " ".join(type_tokens).lower()
        cat_and_type = f"{desc} {type_str}".lower()
        is_repayment = "repayment" in cat_and_type
        is_refund = "refund" in cat_and_type
        is_credit = is_repayment or is_refund
        signed = amount if is_credit else -amount
        txn_type = (
            TxnType.cc_payment if is_repayment
            else TxnType.refund if is_refund
            else TxnType.standard
        )
        full_desc = f"{desc} ({' '.join(type_tokens).strip()})".strip() if type_tokens else desc

        txns.append(ParsedTxn(
            txn_date=txn_date,
            amount=signed,
            description_raw=full_desc or "OneCard Transaction",
            extra={"txn_type": txn_type},
        ))

    return txns


class FederalOneCardPDFParser(BaseParser):
    bank_name = "Federal Bank"
    account_type = "credit_card"

    @classmethod
    def detect(cls, file: Path, *, password: str | None = None) -> bool:
        if file.suffix.lower() != ".pdf":
            return False
        try:
            with pdfplumber.open(file, password=password or "") as pdf:
                if not pdf.pages:
                    return False
                text = (pdf.pages[0].extract_text() or "").lower()
                return "federal bank one credit card statement" in text or (
                    "one credit card number" in text and "federal" in text
                )
        except Exception:
            return False

    def parse(self, file: Path) -> list[ParsedTxn]:
        pw = self._password or ""
        txns: list[ParsedTxn] = []
        with pdfplumber.open(file, password=pw) as pdf:
            if not pdf.pages:
                return []
            p1_text = pdf.pages[0].extract_text() or ""
            period_from, period_to = _extract_period(p1_text)
            for page in pdf.pages[1:]:
                txns.extend(_extract_txns_from_page(page, period_from, period_to))
        return txns

    def statement_summary(self, file: Path) -> StatementSummary | None:
        pw = self._password or ""
        with pdfplumber.open(file, password=pw) as pdf:
            if not pdf.pages:
                return None
            p1_text = pdf.pages[0].extract_text() or ""

        period_from, period_to = _extract_period(p1_text)
        period = (
            f"{period_from.strftime('%d %b %Y')} to {period_to.strftime('%d %b %Y')}"
            if period_from and period_to else ""
        )
        due_m = _DUE_DATE_RE.search(p1_text)
        total_m = _TOTAL_DUE_RE.search(p1_text)
        if not due_m or not total_m:
            return None

        due_date = _parse_full_date(due_m.group(1))
        total_due = _parse_amount(total_m.group(1))
        if due_date is None or total_due is None:
            return None

        min_m = _MIN_DUE_RE.search(p1_text)
        min_due = _parse_amount(min_m.group(1)) if min_m else None

        card_m = _CARD_RE.search(p1_text)
        last4 = card_m.group(1) if card_m else None

        stmt_m = _STMT_DATE_RE.search(p1_text)
        stmt_date = _parse_full_date(stmt_m.group(1)) if stmt_m else period_to

        return StatementSummary(
            total_due=total_due,
            min_due=min_due,
            due_date=due_date,
            statement_period=period,
            statement_date=stmt_date,
            last4=last4,
        )

    def statement_balance(self, file: Path) -> tuple[Decimal, date] | None:
        summary = self.statement_summary(file)
        if summary and summary.total_due is not None:
            return summary.total_due, summary.statement_date or summary.due_date
        return None
