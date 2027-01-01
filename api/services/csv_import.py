"""Generic CSV transaction import: preview columns, parse rows, commit edits."""

from __future__ import annotations

import csv
import hashlib
import io
import re
import uuid
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.transactions import Transaction, TxnType
from api.schemas.transactions import resolve_txn_type

_DATE_HEADERS = ("date", "txn date", "transaction date", "value date", "posted date")
_DESC_HEADERS = ("description", "narration", "particulars", "remarks", "details", "memo")
_AMOUNT_HEADERS = ("amount", "txn amount", "transaction amount", "value")
_DEBIT_HEADERS = ("debit", "withdrawal", "withdrawl", "dr")
_CREDIT_HEADERS = ("credit", "deposit", "cr")
_MERCHANT_HEADERS = ("merchant", "payee", "counterparty")
_CATEGORY_HEADERS = ("category",)
_NOTES_HEADERS = ("notes", "note", "comment")

_DATE_FORMATS = (
    ("%Y-%m-%d", "YYYY-MM-DD"),
    ("%d/%m/%Y", "DD/MM/YYYY"),
    ("%d-%m-%Y", "DD-MM-YYYY"),
    ("%m/%d/%Y", "MM/DD/YYYY"),
    ("%d/%m/%y", "DD/MM/YY"),
)


def _norm(header: str) -> str:
    return re.sub(r"\s+", " ", (header or "").strip().lower())


def _pick(headers: list[str], candidates: tuple[str, ...]) -> str | None:
    normalized = {_norm(h): h for h in headers}
    for cand in candidates:
        if cand in normalized:
            return normalized[cand]
    for h in headers:
        n = _norm(h)
        if any(cand in n for cand in candidates):
            return h
    return None


def _detect_date_format(samples: list[str]) -> str:
    for raw in samples:
        value = (raw or "").strip()
        if not value:
            continue
        for fmt, label in _DATE_FORMATS:
            try:
                datetime.strptime(value, fmt)
                return label
            except ValueError:
                continue
    return "YYYY-MM-DD"


def preview_csv(csv_text: str) -> dict:
    reader = csv.DictReader(io.StringIO(csv_text))
    headers = list(reader.fieldnames or [])
    rows = list(reader)
    mapping = {
        "date": _pick(headers, _DATE_HEADERS),
        "description": _pick(headers, _DESC_HEADERS),
        "amount": _pick(headers, _AMOUNT_HEADERS),
        "debit": _pick(headers, _DEBIT_HEADERS),
        "credit": _pick(headers, _CREDIT_HEADERS),
        "merchant": _pick(headers, _MERCHANT_HEADERS),
        "category": _pick(headers, _CATEGORY_HEADERS),
        "notes": _pick(headers, _NOTES_HEADERS),
    }
    date_samples = [r.get(mapping["date"] or "", "") for r in rows[:8]]
    amount_mode = "signed"
    if not mapping["amount"] and (mapping["debit"] or mapping["credit"]):
        amount_mode = "debit_credit"
    return {
        "headers": headers,
        "sample_rows": rows[:8],
        "suggested_mapping": mapping,
        "date_format": _detect_date_format(date_samples),
        "amount_mode": amount_mode,
        "row_count": len(rows),
    }


def _parse_date(value: str, date_format: str) -> date:
    labels = {label: fmt for fmt, label in _DATE_FORMATS}
    fmt = labels.get(date_format, "%Y-%m-%d")
    return datetime.strptime(value.strip(), fmt).date()


def _parse_amount(value: str) -> Decimal:
    cleaned = (value or "").replace(",", "").replace("₹", "").strip()
    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = "-" + cleaned[1:-1]
    return Decimal(cleaned)


def parse_import(
    csv_text: str,
    mapping: dict,
    date_format: str = "YYYY-MM-DD",
    amount_mode: str = "signed",
) -> dict:
    if not mapping.get("date") or not mapping.get("description"):
        raise ValueError("Map the date and description columns before parsing")
    if amount_mode == "debit_credit":
        if not mapping.get("debit") and not mapping.get("credit"):
            raise ValueError("Map a debit or credit column before parsing")
    elif not mapping.get("amount"):
        raise ValueError("Map the amount column before parsing")
    reader = csv.DictReader(io.StringIO(csv_text))
    parsed: list[dict] = []
    errors: list[dict] = []
    for idx, raw in enumerate(reader, start=2):
        try:
            date_val = _parse_date(raw.get(mapping.get("date") or "", ""), date_format)
            description = (raw.get(mapping.get("description") or "", "") or "").strip()
            if not description:
                raise ValueError("description is empty")
            if amount_mode == "debit_credit":
                debit = (raw.get(mapping.get("debit") or "", "") or "").strip()
                credit = (raw.get(mapping.get("credit") or "", "") or "").strip()
                if debit:
                    amount = -abs(_parse_amount(debit))
                elif credit:
                    amount = abs(_parse_amount(credit))
                else:
                    raise ValueError("missing debit/credit amount")
            else:
                amount = _parse_amount(raw.get(mapping.get("amount") or "", ""))
            parsed.append({
                "txn_date": date_val.isoformat(),
                "amount": str(amount),
                "description": description,
                "merchant": (raw.get(mapping.get("merchant") or "", "") or "").strip() or None,
                "category": (raw.get(mapping.get("category") or "", "") or "").strip() or None,
                "notes": (raw.get(mapping.get("notes") or "", "") or "").strip() or None,
            })
        except (ValueError, InvalidOperation, KeyError) as exc:
            errors.append({"line": idx, "error": str(exc), "raw": raw})
    return {"rows": parsed, "errors": errors}


async def commit_import(
    session: AsyncSession,
    person_id: UUID,
    account_id: UUID,
    rows: list[dict],
) -> dict:
    inserted = 0
    skipped = 0
    inserted_ids: list[UUID] = []
    for row in rows:
        try:
            txn_date = date.fromisoformat(str(row["txn_date"]))
            amount = Decimal(str(row["amount"]))
            description = str(row["description"]).strip()
        except (KeyError, InvalidOperation, ValueError) as exc:
            raise ValueError(f"Each import row needs txn_date, amount, and description ({exc})") from exc
        if not description:
            raise ValueError("Each import row needs a description")
        row_hash = hashlib.sha256(
            f"csv|{account_id}|{txn_date}|{amount}|{description}".encode()
        ).hexdigest()
        existing = (
            await session.execute(
                select(Transaction.id).where(
                    Transaction.account_id == account_id,
                    Transaction.source_row_hash == row_hash,
                )
            )
        ).scalar_one_or_none()
        if existing:
            skipped += 1
            continue
        category = row.get("category")
        txn = Transaction(
            id=uuid.uuid4(),
            person_id=person_id,
            account_id=account_id,
            txn_date=txn_date,
            amount=amount,
            txn_type=resolve_txn_type(category, TxnType.standard),
            description_raw=description,
            merchant_clean=row.get("merchant"),
            user_category=category,
            notes=row.get("notes"),
            source_row_hash=row_hash,
            source="manual",
            confidence="manual",
            is_pending=False,
            observation_count=1,
            needs_review=category is None,
        )
        session.add(txn)
        inserted_ids.append(txn.id)
        inserted += 1
    await session.commit()
    if inserted_ids:
        from api.services.categorization import apply_rules_to_txn
        for txn_id in inserted_ids:
            await apply_rules_to_txn(session, txn_id, person_id)
    return {"inserted": inserted, "skipped": skipped}
