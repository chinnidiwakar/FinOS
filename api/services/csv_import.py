"""Generic CSV transaction import: preview columns, parse rows, commit edits."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import uuid
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.transactions import Transaction, TxnType
from api.schemas.transactions import resolve_txn_type
from api.services.merchant_matching import match_new_transactions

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
_DATE_LABELS = {label for _, label in _DATE_FORMATS}
_AMOUNT_MODES = {"signed", "debit_credit"}
_MAP_KEYS = {"date", "description", "amount", "debit", "credit", "merchant", "category", "notes"}
_AMOUNT_RE = re.compile(r"^-?\d+(\.\d{1,4})?$")
_MAX_AMOUNT = Decimal("100000000000000")


def _norm(header: str) -> str:
    return re.sub(r"\s+", " ", (header or "").strip().lower())


def _pick(headers: list[str], candidates: tuple[str, ...]) -> str | None:
    normalized = {_norm(h): h for h in headers}
    for cand in candidates:
        if cand in normalized:
            return normalized[cand]
    for header in headers:
        name = _norm(header)
        if "date" in name:
            continue
        tokens = set(re.findall(r"[a-z0-9]+", name))
        if any((cand in tokens) if len(cand) <= 2 else (cand in name) for cand in candidates):
            return header
    return None


def _detect_date_format(samples: list[str]) -> str:
    values = [raw.strip() for raw in samples if raw and raw.strip()]
    dated = []
    for value in values:
        if any(_parses(value, fmt) for fmt, _label in _DATE_FORMATS):
            dated.append(value)
    if not dated:
        return "YYYY-MM-DD"
    for fmt, label in _DATE_FORMATS:
        if all(_parses(value, fmt) for value in dated):
            return label
    return "YYYY-MM-DD"


def _parses(value: str, fmt: str) -> bool:
    try:
        datetime.strptime(value, fmt)
        return True
    except ValueError:
        return False


def _headers(csv_text: str) -> list[str]:
    csv_text = csv_text.lstrip("\ufeff")
    reader = csv.reader(io.StringIO(csv_text))
    try:
        headers = next(reader)
    except StopIteration as exc:
        raise ValueError("CSV file is empty") from exc
    cleaned = [header.strip() for header in headers]
    if not cleaned or any(not header for header in cleaned):
        raise ValueError("Every CSV column needs a header")
    if len(set(cleaned)) != len(cleaned):
        raise ValueError("CSV headers must be unique")
    return cleaned


def _looks_headerless(headers: list[str]) -> bool:
    known = _DATE_HEADERS + _DESC_HEADERS + _AMOUNT_HEADERS + _DEBIT_HEADERS + _CREDIT_HEADERS
    if any(_norm(header) in known or any(token in _norm(header) for token in known) for header in headers):
        return False
    return any(re.fullmatch(r"\d{4}-\d{2}-\d{2}", header) or re.fullmatch(r"-?\d+(\.\d+)?", header) for header in headers)


def preview_csv(csv_text: str) -> dict:
    csv_text = csv_text.lstrip("\ufeff")
    headers = _headers(csv_text)
    reader = csv.DictReader(io.StringIO(csv_text))
    rows = [{key: "" if value is None else str(value) for key, value in row.items() if key} for row in reader]
    unused = list(headers)

    def take(candidates: tuple[str, ...]) -> str | None:
        choice = _pick(unused, candidates)
        if choice in unused:
            unused.remove(choice)
        return choice

    mapping = {
        "date": take(_DATE_HEADERS),
        "description": take(_DESC_HEADERS),
        "debit": take(_DEBIT_HEADERS),
        "credit": take(_CREDIT_HEADERS),
        "amount": take(_AMOUNT_HEADERS),
        "merchant": take(_MERCHANT_HEADERS),
        "category": take(_CATEGORY_HEADERS),
        "notes": take(_NOTES_HEADERS),
    }
    date_samples = [row.get(mapping["date"] or "", "") for row in rows[:8]]
    split_columns = {mapping["debit"], mapping["credit"]} - {None}
    amount_mode = "debit_credit" if mapping["debit"] and mapping["credit"] and mapping["amount"] in split_columns | {None} else "signed"
    if amount_mode == "debit_credit":
        mapping["amount"] = None
    return {
        "headers": headers,
        "sample_rows": rows[:8],
        "suggested_mapping": mapping,
        "date_format": _detect_date_format(date_samples),
        "amount_mode": amount_mode,
        "row_count": len(rows),
        "ai_used": False,
        "ai_message": None,
        "headerless": _looks_headerless(headers),
    }


def _column_type(values: list[str]) -> str:
    sample = [value.strip() for value in values if value and value.strip()]
    if sample and all(re.fullmatch(r"-?\d+(\.\d+)?", value.replace(",", "")) for value in sample):
        return "number"
    if sample and all(re.search(r"\d", value) and re.search(r"[-/]", value) for value in sample):
        return "date"
    return "text"


async def suggest_mapping(preview: dict) -> dict:
    """Ask the model about headers and coarse types only. Never send cell values."""
    if preview.get("headerless"):
        preview["ai_message"] = "This file has no header row, so column hints were skipped."
        return preview
    from api.services import categorization

    columns = []
    for header in preview["headers"]:
        values = [row.get(header, "") for row in preview["sample_rows"]]
        columns.append({"header": header, "type": _column_type(values)})
    prompt = (
        "Suggest a CSV column mapping. Use only these headers and types. "
        "Return JSON with suggested_mapping, date_format, and amount_mode.\n"
        + json.dumps(columns)
    )
    try:
        raw = await categorization.complete_text(prompt, 300)
        parsed = json.loads(raw)
        mapping = parsed["suggested_mapping"]
        date_format = parsed["date_format"]
        amount_mode = parsed["amount_mode"]
        _validate_mapping(mapping, preview["headers"], date_format, amount_mode)
    except Exception:
        preview["ai_used"] = False
        preview["ai_message"] = "Column hints were unavailable. Local mapping is unchanged."
        return preview
    preview["suggested_mapping"] = {key: mapping.get(key) for key in _MAP_KEYS}
    preview["date_format"] = date_format
    preview["amount_mode"] = amount_mode
    preview["ai_used"] = True
    preview["ai_message"] = None
    return preview


def validate_profile_mapping(mapping: dict, date_format: str, amount_mode: str) -> None:
    """Validate a saved CSV mapping profile (no file headers available yet)."""
    if date_format not in _DATE_LABELS:
        raise ValueError("Choose a supported date format")
    if amount_mode not in _AMOUNT_MODES:
        raise ValueError("Amount mode must be signed or debit_credit")
    if not isinstance(mapping, dict):
        raise ValueError("Mapping is required")
    unknown = set(mapping) - _MAP_KEYS
    if unknown:
        raise ValueError("Mapping contains an unknown field")
    used = []
    for _key, column in mapping.items():
        if column in (None, ""):
            continue
        if not isinstance(column, str):
            raise ValueError("Mapped columns must be strings")
        used.append(column)
    if len(used) != len(set(used)):
        raise ValueError("Each field needs its own column")
    if not mapping.get("date") or not mapping.get("description"):
        raise ValueError("Map the date and description columns before parsing")
    if amount_mode == "debit_credit":
        if not mapping.get("debit") or not mapping.get("credit"):
            raise ValueError("Map both debit and credit columns before parsing")
    elif not mapping.get("amount"):
        raise ValueError("Map the amount column before parsing")


def _validate_mapping(mapping: dict, headers: list[str], date_format: str, amount_mode: str) -> None:
    if date_format not in _DATE_LABELS:
        raise ValueError("Choose a supported date format")
    if amount_mode not in _AMOUNT_MODES:
        raise ValueError("Amount mode must be signed or debit_credit")
    if not isinstance(mapping, dict):
        raise ValueError("Mapping is required")
    unknown = set(mapping) - _MAP_KEYS
    if unknown:
        raise ValueError("Mapping contains an unknown field")
    used = []
    for key, column in mapping.items():
        if column in (None, ""):
            continue
        if column not in headers:
            raise ValueError(f"Mapped column {column} is not in the file")
        used.append(column)
    if len(used) != len(set(used)):
        raise ValueError("Each field needs its own column")
    if not mapping.get("date") or not mapping.get("description"):
        raise ValueError("Map the date and description columns before parsing")
    if amount_mode == "debit_credit":
        if not mapping.get("debit") or not mapping.get("credit"):
            raise ValueError("Map both debit and credit columns before parsing")
    elif not mapping.get("amount"):
        raise ValueError("Map the amount column before parsing")


def _parse_date(value: str, date_format: str) -> date:
    labels = {label: fmt for fmt, label in _DATE_FORMATS}
    fmt = labels.get(date_format)
    if fmt is None:
        raise ValueError("Choose a supported date format")
    return datetime.strptime(value.strip(), fmt).date()


def parse_amount(value: str) -> Decimal:
    text = (value or "").strip()
    if not _AMOUNT_RE.fullmatch(text):
        raise ValueError("Amount must be a plain decimal")
    amount = Decimal(text)
    if amount == 0 or abs(amount) >= _MAX_AMOUNT:
        raise ValueError("Amount is out of range")
    return amount


def _debit_credit_amount(debit: str, credit: str) -> Decimal:
    debit_value = parse_amount(debit) if debit.strip() not in {"", "0", "0.0", "0.00", "0.000", "0.0000"} else None
    credit_value = parse_amount(credit) if credit.strip() not in {"", "0", "0.0", "0.00", "0.000", "0.0000"} else None
    if debit_value is not None and credit_value is not None:
        raise ValueError("Debit and credit cannot both have an amount")
    if debit_value is None and credit_value is None:
        raise ValueError("Missing debit or credit amount")
    if debit_value is not None:
        return -abs(debit_value)
    return abs(credit_value)


def parse_import(
    csv_text: str,
    mapping: dict,
    date_format: str = "YYYY-MM-DD",
    amount_mode: str = "signed",
) -> dict:
    csv_text = csv_text.lstrip("\ufeff")
    headers = _headers(csv_text)
    _validate_mapping(mapping, headers, date_format, amount_mode)
    reader = csv.DictReader(io.StringIO(csv_text))
    parsed: list[dict] = []
    errors: list[dict] = []
    for idx, raw in enumerate(reader, start=2):
        extra = raw.get(None)
        clean = {key: "" if value is None else str(value) for key, value in raw.items() if key}
        try:
            if extra or any(clean.get(header, "") == "" and header not in raw for header in headers):
                raise ValueError("Row does not match the header")
            if any(header not in raw or raw.get(header) is None for header in headers):
                raise ValueError("Row does not match the header")
            date_val = _parse_date(clean.get(mapping.get("date") or "", ""), date_format)
            description = (clean.get(mapping.get("description") or "", "") or "").strip()
            if not description:
                raise ValueError("description is empty")
            if amount_mode == "debit_credit":
                amount = _debit_credit_amount(
                    clean.get(mapping.get("debit") or "", ""),
                    clean.get(mapping.get("credit") or "", ""),
                )
            else:
                amount = parse_amount(clean.get(mapping.get("amount") or "", ""))
            parsed.append({
                "line": idx,
                "txn_date": date_val.isoformat(),
                "amount": format(amount, "f"),
                "description": description,
                "merchant": (clean.get(mapping.get("merchant") or "", "") or "").strip() or None,
                "category": (clean.get(mapping.get("category") or "", "") or "").strip() or None,
                "notes": (clean.get(mapping.get("notes") or "", "") or "").strip() or None,
            })
        except (ValueError, InvalidOperation, KeyError) as exc:
            errors.append({"line": idx, "error": str(exc), "raw": clean})
    return {"rows": parsed, "errors": errors}


def _amount_forms(amount: Decimal) -> set[str]:
    forms = {str(amount), format(amount, "f")}
    normalized = amount.normalize()
    forms.add(format(normalized, "f"))
    forms.add(str(normalized))
    if amount == amount.to_integral():
        forms.add(str(int(amount)))
    text = format(amount, "f")
    if "." in text:
        forms.add(text.rstrip("0").rstrip("."))
        whole, frac = text.split(".", 1)
        forms.add(f"{whole}.{frac.rstrip('0') or '0'}")
    return {form for form in forms if form}


def _row_hashes(account_id: UUID, txn_date: date, amount: Decimal, description: str) -> set[str]:
    return {
        hashlib.sha256(f"csv|{account_id}|{txn_date}|{form}|{description}".encode()).hexdigest()
        for form in _amount_forms(amount)
    }


def _validated_row(row: dict) -> tuple[date, Decimal, str]:
    try:
        txn_date = date.fromisoformat(str(row["txn_date"]))
        amount = parse_amount(str(row["amount"]))
        description = str(row["description"]).strip()
    except (KeyError, InvalidOperation, ValueError) as exc:
        raise ValueError(f"Each import row needs txn_date, amount, and description ({exc})") from exc
    if not description:
        raise ValueError("Each import row needs a description")
    return txn_date, amount, description


async def commit_import(
    session: AsyncSession,
    person_id: UUID,
    account_id: UUID,
    rows: list[dict],
) -> dict:
    prepared = [_validated_row(row) + (row,) for row in rows]
    candidate_hashes: set[str] = set()
    for txn_date, amount, description, _row in prepared:
        candidate_hashes |= _row_hashes(account_id, txn_date, amount, description)
    existing = set()
    if candidate_hashes:
        existing = set((await session.execute(
            select(Transaction.source_row_hash).where(
                Transaction.account_id == account_id,
                Transaction.source_row_hash.in_(candidate_hashes),
            )
        )).scalars())

    inserted_rows: list[Transaction] = []
    seen: set[str] = set()
    skipped = 0
    try:
        for txn_date, amount, description, row in prepared:
            hashes = _row_hashes(account_id, txn_date, amount, description)
            canonical = hashlib.sha256(
                f"csv|{account_id}|{txn_date}|{format(amount.normalize(), 'f')}|{description}".encode()
            ).hexdigest()
            if hashes & existing or canonical in seen:
                skipped += 1
                continue
            seen.add(canonical)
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
                source_row_hash=canonical,
                source="manual",
                confidence="manual",
                is_pending=False,
                observation_count=1,
                needs_review=category is None,
            )
            session.add(txn)
            inserted_rows.append(txn)
        if inserted_rows:
            await match_new_transactions(session, person_id, inserted_rows)
            from api.repos.category_rules import get_active_rules_ordered
            from api.services.categorization import _apply_rules_to_one

            rules = await get_active_rules_ordered(session, person_id)
            hits: dict[UUID, int] = {}
            for txn in inserted_rows:
                _changed, rule_id = _apply_rules_to_one(txn, rules)
                if rule_id is not None:
                    hits[rule_id] = hits.get(rule_id, 0) + 1
            for rule in rules:
                if rule.id in hits:
                    rule.hit_count += hits[rule.id]
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    return {"inserted": len(inserted_rows), "skipped": skipped}
