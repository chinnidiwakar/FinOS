"""AI PDF extraction fallback for statements no registered parser matches.

Only invoked when the caller explicitly opted in (``use_ai=True`` on upload).
Statement text is sent to the configured LLM (Gemini or Anthropic via
``categorization.complete_text``); extracted rows are always flagged
needs_review for human confirmation.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.transactions import TxnType
from api.repos.bills import upsert_bill
from api.repos.holdings import upsert_holding_valuation
from api.services.categorization import apply_rules, complete_text
from api.services.matcher import Candidate, match_or_insert
from parsers.base import ParsedTxn
from parsers.pdf_text import extract_pdf_text

_DATE_FORMATS = (
    "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d-%b-%Y", "%d %b %Y",
    "%d/%m/%y", "%d-%m-%y", "%Y/%m/%d",
)
_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)
_AMOUNT_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?$")


@dataclass
class AiStatementSummary:
    last4: str | None = None
    statement_period: str | None = None
    statement_date: date | None = None
    due_date: date | None = None
    total_due: Decimal | None = None
    min_due: Decimal | None = None
    opening_balance: Decimal | None = None
    closing_balance: Decimal | None = None


@dataclass
class AiStatementExtraction:
    transactions: list[ParsedTxn] = field(default_factory=list)
    summary: AiStatementSummary = field(default_factory=AiStatementSummary)


def _parse_json_object(text: str) -> dict:
    raw = (text or "").strip()
    match = _FENCE_RE.search(raw)
    if match:
        raw = match.group(1).strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("AI extraction did not return JSON")
    try:
        data = json.loads(raw[start : end + 1])
    except json.JSONDecodeError as exc:
        raise ValueError("AI extraction returned invalid JSON") from exc
    if not isinstance(data, dict):
        raise ValueError("AI extraction JSON must be an object")
    return data


def _parse_date(value) -> date | None:
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _parse_decimal(value) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    if not text:
        return None
    negative = text.startswith("(") and text.endswith(")")
    text = text.strip("()").replace(",", "").replace("₹", "").replace("$", "").strip()
    text = text.replace("Cr", "").replace("CR", "").strip()
    if not _AMOUNT_RE.fullmatch(text):
        return None
    try:
        amount = Decimal(text)
    except InvalidOperation:
        return None
    return -amount if negative else amount


def parse_ai_statement_json(text: str) -> AiStatementExtraction:
    data = _parse_json_object(text)
    summary = AiStatementSummary(
        last4=str(data["last4"]).strip()[-4:] if data.get("last4") else None,
        statement_period=str(data["statement_period"]).strip()[:64] if data.get("statement_period") else None,
        statement_date=_parse_date(data.get("statement_date")),
        due_date=_parse_date(data.get("due_date")),
        total_due=_parse_decimal(data.get("total_due")),
        min_due=_parse_decimal(data.get("min_due")),
        opening_balance=_parse_decimal(data.get("opening_balance")),
        closing_balance=_parse_decimal(data.get("closing_balance")),
    )
    txns: list[ParsedTxn] = []
    rows = data.get("transactions") or []
    if not isinstance(rows, list):
        raise ValueError("AI extraction transactions must be a list")
    for row in rows:
        if not isinstance(row, dict):
            continue
        txn_date = _parse_date(row.get("date"))
        description = str(row.get("description") or "").strip()[:500]
        amount = _parse_decimal(row.get("amount"))
        if txn_date is None or not description or amount is None or amount == 0:
            continue
        txns.append(
            ParsedTxn(
                txn_date=txn_date,
                amount=amount,
                description_raw=description,
                balance=_parse_decimal(row.get("balance")),
            )
        )
    if not txns:
        raise ValueError("AI extraction found no readable transactions")
    return AiStatementExtraction(transactions=txns, summary=summary)


def _build_prompt(text: str) -> str:
    return (
        "You extract bank/card statement data from raw statement text. "
        "Return ONLY a JSON object with this shape:\n"
        '{"last4": string|null, "statement_period": string|null, '
        '"statement_date": "YYYY-MM-DD"|null, "due_date": "YYYY-MM-DD"|null, '
        '"total_due": string|number|null, "min_due": string|number|null, '
        '"opening_balance": string|number|null, "closing_balance": string|number|null, '
        '"transactions": [{"date": "YYYY-MM-DD", "description": string, '
        '"amount": number, "balance": number|null}]}\n'
        "Rules: list every transaction row you can read. Amount is negative for debits/outflows "
        "and positive for credits/inflows. Never invent rows. Omit rows you cannot read.\n"
        "Statement text:\n---\n"
        f"{text}\n---"
    )


async def extract_statement_with_ai(text: str) -> AiStatementExtraction:
    reply = await complete_text(_build_prompt(text), 4000)
    return parse_ai_statement_json(reply)


def _read_text_with_candidates(path: Path, passwords: list[str | None]) -> str:
    ordered: list[str | None] = []
    for pw in [*passwords, None]:
        if pw not in ordered:
            ordered.append(pw)
    for pw in ordered:
        try:
            text = extract_pdf_text(path, password=pw)
        except Exception:
            continue
        if len(text.strip()) >= 20:
            return text
    raise ValueError("Could not extract readable text from the PDF (wrong password or unreadable scan)")


async def ingest_statement_with_ai(
    db: AsyncSession,
    holding_id: UUID,
    person_id: UUID,
    filename: str,
    path: Path,
    password_candidates: list[str | None],
    *,
    source_ref: str | None = None,
) -> tuple[int, int, AiStatementSummary]:
    """Extract with the LLM and ingest the rows flagged for review."""
    text = _read_text_with_candidates(path, password_candidates)
    extraction = await extract_statement_with_ai(text)
    summary = extraction.summary

    if summary.due_date is not None and summary.total_due is not None:
        biller = "AI statement"
        if summary.last4:
            biller = f"AI statement ••{summary.last4}"
        await upsert_bill(
            db,
            person_id=person_id,
            kind="cc_statement",
            biller=biller,
            due_date=summary.due_date,
            amount_due=summary.total_due,
            min_due=summary.min_due,
            account_id=holding_id,
            statement_period=summary.statement_period,
            source="manual",
            source_ref=source_ref,
        )
        await db.commit()

    inserted = skipped = 0
    touched: list[UUID] = []
    for txn in extraction.transactions:
        candidate = Candidate(
            account_id=holding_id,
            person_id=person_id,
            txn_date=txn.txn_date,
            amount=txn.amount,
            description_raw=txn.description_raw,
            source="statement",
            txn_type=TxnType.standard,
            txn_ref=None,
            merchant_clean=None,
            balance=txn.balance,
        )
        txn_id, status = await match_or_insert(db, candidate)
        await db.commit()
        if status in ("inserted", "merged"):
            inserted += 1
            touched.append(txn_id)
        else:
            skipped += 1

    if summary.closing_balance is not None and summary.statement_date is not None:
        await upsert_holding_valuation(db, holding_id, summary.statement_date, summary.closing_balance)
        await db.commit()

    try:
        await apply_rules(db, person_id)
    except Exception:
        pass

    if touched:
        from api.models.transactions import Transaction

        rows = (
            await db.execute(select(Transaction).where(Transaction.id.in_(touched)))
        ).scalars().all()
        for row in rows:
            row.needs_review = True
        await db.commit()

    try:
        from api.services.bills import reconcile_bills

        await reconcile_bills(db, person_id)
    except Exception:
        pass

    return inserted, skipped, summary
