"""
Full personal data export & restore (ZIP backup).

GET  /v1/export/zip     → Streams a formula-safe ZIP archive containing all
                         personal accounts, investments, counterparties, tags,
                         transactions (incl. nature/counterparty/time), splits,
                         attachments (blob + metadata), bills, recurring
                         series, category rules and manifest.json.
                         Never exports passwords, OAuth tokens, or API keys.

POST /v1/export/import → Restores a ZIP produced by /v1/export/zip into the
                         authenticated user's profile. Idempotent: remaps old
                         IDs to new UUIDs and skips rows that already exist.

Schema v2 is a superset of v1: existing CSV names/columns are unchanged and
new columns/files are appended, so importing an old v1 backup still works.
"""

from __future__ import annotations

import csv
import io
import json
import zipfile
from datetime import date, datetime, time, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from api.core.config import settings
from api.core.deps import DB, PersonID
from api.models.bills import Bill
from api.models.counterparties import Counterparty
from api.models.holdings import Holding
from api.models.planning import Tag, TransactionAttachment, TransactionTag
from api.models.recurring import RecurringSeries
from api.models.transactions import (
    CategoryRule,
    Transaction,
    TransactionSplit,
    TxnType,
    VALID_NATURES,
)
from api.repos.holdings import get_latest_valuations, upsert_holding_valuation
from api.repos.transactions import compute_source_row_hash
from api.routes.v1.attachments import _ALLOWED_EXTS

router = APIRouter()

_INVESTMENT_TYPES = {"stock", "etf", "mutual_fund", "us_stock", "ppf", "nps", "epf", "gold", "fd"}
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_MAX_ZIP_BYTES = 50 * 1024 * 1024  # 50 MB upload guard
_MAX_CSV_ENTRY_BYTES = 50 * 1024 * 1024
_MAX_ATTACHMENT_BYTES = 15 * 1024 * 1024  # per attachment
_MAX_TOTAL_ATTACHMENT_BYTES = 100 * 1024 * 1024  # per import
_SCHEMA_VERSION = 3


def _safe_cell(val: object) -> str:
    if val is None:
        return ""
    if isinstance(val, (dict, list)):
        s = json.dumps(val, ensure_ascii=False)
    elif hasattr(val, "value"):
        s = str(val.value)
    else:
        s = str(val)
    if s and s[0] in _FORMULA_PREFIXES and not isinstance(val, (int, float, Decimal)):
        return "'" + s
    return s


def _strip_csv_guard(val: object) -> str:
    if not isinstance(val, str):
        return "" if val is None else str(val)
    if len(val) >= 2 and val[0] == "'" and val[1] in _FORMULA_PREFIXES:
        return val[1:]
    return val


def _to_csv_bytes(headers: list[str], rows: list[list[object]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    for row in rows:
        writer.writerow([_safe_cell(c) for c in row])
    return buf.getvalue().encode("utf-8")


# ── Pure import-validation helpers (unit-testable without a DB) ───────────────

def _parse_bool(value: object, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    text = str(value).strip().lower()
    if text in ("true", "1", "yes", "y"):
        return True
    if text in ("false", "0", "no", "n"):
        return False
    return default


def _parse_int(value: object, default: int = 0) -> int:
    if value is None or str(value).strip() == "":
        return default
    try:
        return int(Decimal(str(value).strip()))
    except (InvalidOperation, ValueError):
        return default


def _parse_decimal(value: object) -> Decimal | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        return Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None


def _parse_date(value: object) -> date | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        return None


def _parse_time(value: object) -> time | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        return time.fromisoformat(str(value).strip())
    except ValueError:
        return None


def _safe_attachment_filename(filename: object) -> tuple[str, str] | None:
    """Return (safe_basename, lower_ext) or None when disallowed/unsafe."""
    if filename is None:
        return None
    raw = str(filename).replace("\\", "/").replace("\x00", "")
    # Take only the basename, regardless of separator style.
    base = raw.rsplit("/", 1)[-1].strip()
    if not base or base in (".", ".."):
        return None
    ext = Path(base).suffix.lower()
    if ext not in _ALLOWED_EXTS:
        return None
    stem = base[: -len(ext)] if ext else base
    max_stem = max(1, 255 - len(ext))
    return f"{stem[:max_stem]}{ext}", ext


def _validate_split_sum(amounts: list[Decimal], target_abs: Decimal) -> bool:
    if not amounts or any(a <= 0 for a in amounts):
        return False
    total = sum(amounts, Decimal("0"))
    return abs(total - Decimal(str(target_abs))) <= Decimal("0.01")


def _expected_blob_entry(att_id_raw: object, blob_path: object) -> str | None:
    """Validate an attachment row's id/path and return the only ZIP entry we'll read."""
    try:
        att_uuid = UUID(str(att_id_raw).strip())
    except (ValueError, TypeError, AttributeError):
        return None
    expected = f"attachments/{att_uuid}"
    provided = str(blob_path or "").strip()
    if provided != expected:
        return None
    return expected


def _is_within(base: Path, target: Path) -> bool:
    try:
        target.relative_to(base)
        return True
    except ValueError:
        return False


def _read_zip_entry_limited(
    zf: zipfile.ZipFile, name: str, max_bytes: int
) -> bytes | None:
    """Read a ZIP entry with a hard decompressed size cap (zip-bomb guard)."""
    try:
        info = zf.getinfo(name)
    except KeyError:
        return None
    if info.is_dir() or info.file_size > max_bytes:
        return None
    try:
        with zf.open(info, "r") as handle:
            data = handle.read(max_bytes + 1)
    except (KeyError, RuntimeError, zipfile.BadZipFile, OSError):
        return None
    if len(data) > max_bytes:
        return None
    return data


def _documents_base_dir() -> Path:
    return Path(settings.documents_dir).resolve()


# ── Export ────────────────────────────────────────────────────────────────────

@router.get("/zip")
async def export_zip(db: DB, person_id: PersonID):
    holdings = (
        await db.execute(select(Holding).where(Holding.person_id == person_id))
    ).scalars().all()
    vals = await get_latest_valuations(db, [h.id for h in holdings])

    txns = (
        await db.execute(
            select(Transaction)
            .where(Transaction.person_id == person_id)
            .order_by(Transaction.txn_date.asc(), Transaction.created_at.asc())
        )
    ).scalars().all()

    bills = (
        await db.execute(select(Bill).where(Bill.person_id == person_id))
    ).scalars().all()

    recurring = (
        await db.execute(select(RecurringSeries).where(RecurringSeries.person_id == person_id))
    ).scalars().all()

    rules = (
        await db.execute(select(CategoryRule).where(CategoryRule.person_id == person_id))
    ).scalars().all()

    counterparties = (
        await db.execute(select(Counterparty).where(Counterparty.person_id == person_id))
    ).scalars().all()

    tags = (
        await db.execute(select(Tag).where(Tag.person_id == person_id))
    ).scalars().all()

    transaction_tags = (
        await db.execute(
            select(TransactionTag)
            .join(Transaction, Transaction.id == TransactionTag.transaction_id)
            .join(Tag, Tag.id == TransactionTag.tag_id)
            .where(Transaction.person_id == person_id, Tag.person_id == person_id)
        )
    ).scalars().all()

    splits = (
        await db.execute(
            select(TransactionSplit)
            .join(Transaction, Transaction.id == TransactionSplit.transaction_id)
            .where(Transaction.person_id == person_id)
        )
    ).scalars().all()

    attachments = (
        await db.execute(
            select(TransactionAttachment).where(TransactionAttachment.person_id == person_id)
        )
    ).scalars().all()

    holding_headers = [
        "id", "holding_type", "nickname", "institution", "currency",
        "is_asset", "is_active", "current_balance", "balance_as_of", "metadata_json",
    ]
    acct_rows, inv_rows = [], []
    for h in holdings:
        snap = vals.get(h.id)
        row = [
            str(h.id), h.holding_type, h.nickname, h.institution, h.currency,
            h.is_asset, h.is_active,
            str(snap.value) if snap else "",
            str(snap.as_of_date) if snap else "",
            json.dumps(h.metadata_ or {}, ensure_ascii=False),
        ]
        if h.holding_type in _INVESTMENT_TYPES:
            inv_rows.append(row)
        else:
            acct_rows.append(row)

    txn_headers = [
        "id", "account_id", "txn_date", "amount", "fx_currency", "fx_amount", "fx_inr_amount",
        "txn_type", "description_raw", "merchant_clean", "txn_ref",
        "category", "user_category", "notes", "source", "confidence", "is_pending",
        "source_row_hash",
        # v2 appended columns
        "nature", "counterparty_id", "txn_time", "subcategory", "user_subcategory",
        "observation_count", "needs_review",
    ]
    txn_rows = [
        [
            str(t.id), str(t.account_id), str(t.txn_date), str(t.amount),
            t.fx_currency, str(t.fx_amount) if t.fx_amount is not None else "",
            str(t.fx_inr_amount) if t.fx_inr_amount is not None else "",
            t.txn_type, t.description_raw, t.merchant_clean, t.txn_ref,
            t.category, t.user_category, t.notes, t.source, t.confidence, t.is_pending,
            t.source_row_hash or "",
            t.nature or "", str(t.counterparty_id) if t.counterparty_id else "",
            str(t.txn_time) if t.txn_time else "", t.subcategory, t.user_subcategory,
            t.observation_count, t.needs_review,
        ]
        for t in txns
    ]

    cp_headers = ["id", "name", "relationship"]
    cp_rows = [[str(c.id), c.name, c.relationship] for c in counterparties]

    tag_headers = ["id", "name", "color"]
    tag_rows = [[str(t.id), t.name, t.color] for t in tags]

    ttag_headers = ["transaction_id", "tag_id"]
    ttag_rows = [[str(tt.transaction_id), str(tt.tag_id)] for tt in transaction_tags]

    split_headers = ["id", "transaction_id", "amount", "category", "subcategory", "notes"]
    split_rows = [
        [
            str(s.id), str(s.transaction_id), str(s.amount), s.category,
            s.subcategory, s.notes,
        ]
        for s in splits
    ]

    att_headers = ["id", "transaction_id", "filename", "content_type", "file_size", "blob_path"]
    att_rows: list[list[object]] = []
    attachment_blobs: list[tuple[str, bytes]] = []
    base_docs = _documents_base_dir()
    for att in attachments:
        try:
            target = Path(att.storage_path).resolve()
            if not _is_within(base_docs, target) or not target.is_file():
                continue
            if target.stat().st_size > _MAX_ATTACHMENT_BYTES:
                continue
            blob = target.read_bytes()
        except Exception:
            continue
        blob_path = f"attachments/{att.id}"
        attachment_blobs.append((blob_path, blob))
        att_rows.append([
            str(att.id), str(att.transaction_id), att.filename, att.content_type,
            att.file_size, blob_path,
        ])

    bill_headers = [
        "id", "kind", "category", "biller", "account_id", "amount_due", "min_due",
        "due_date", "statement_period", "status", "source",
    ]
    bill_rows = [
        [
            str(b.id), b.kind, b.category, b.biller,
            str(b.account_id) if b.account_id else "",
            str(b.amount_due), str(b.min_due) if b.min_due is not None else "",
            str(b.due_date), b.statement_period, b.status, b.source,
        ]
        for b in bills
    ]

    rec_headers = [
        "id", "merchant_label", "kind", "cadence", "status",
        "typical_amount", "suggested_category", "next_expected",
        # v2 appended columns
        "merchant_key", "confidence", "amount_varies", "occurrences",
        "months_seen", "median_gap_days", "first_seen", "last_seen",
        "llm_verdict", "llm_reason",
    ]
    rec_rows = [
        [
            str(r.id), r.merchant_label, r.kind, r.cadence, r.status,
            str(r.typical_amount), r.suggested_category,
            str(r.next_expected) if r.next_expected else "",
            r.merchant_key, r.confidence, r.amount_varies, r.occurrences,
            r.months_seen,
            r.median_gap_days if r.median_gap_days is not None else "",
            str(r.first_seen) if r.first_seen else "",
            str(r.last_seen) if r.last_seen else "",
            r.llm_verdict, r.llm_reason,
        ]
        for r in recurring
    ]

    rule_headers = [
        "id", "pattern", "pattern_type", "merchant_clean", "category",
        "subcategory", "priority", "is_active",
        # v3 appended columns
        "amount_min", "amount_max", "amount_exact", "label", "position",
        "conditions", "actions",
    ]
    rule_rows = [
        [
            str(r.id), r.pattern, r.pattern_type, r.merchant_clean,
            r.category, r.subcategory, r.priority, r.is_active,
            r.amount_min if r.amount_min is not None else "",
            r.amount_max if r.amount_max is not None else "",
            r.amount_exact if r.amount_exact is not None else "",
            r.label or "", r.position or 0,
            json.dumps(r.conditions) if r.conditions else "",
            json.dumps(r.actions) if r.actions else "",
        ]
        for r in rules
    ]

    manifest = {
        "schema_version": _SCHEMA_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "counts": {
            "accounts": len(acct_rows),
            "investments": len(inv_rows),
            "transactions": len(txn_rows),
            "counterparties": len(cp_rows),
            "tags": len(tag_rows),
            "transaction_tags": len(ttag_rows),
            "transaction_splits": len(split_rows),
            "transaction_attachments": len(att_rows),
            "bills": len(bill_rows),
            "recurring": len(rec_rows),
            "category_rules": len(rule_rows),
        },
    }

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, indent=2))
        zf.writestr("accounts.csv", _to_csv_bytes(holding_headers, acct_rows))
        zf.writestr("investments.csv", _to_csv_bytes(holding_headers, inv_rows))
        zf.writestr("transactions.csv", _to_csv_bytes(txn_headers, txn_rows))
        zf.writestr("counterparties.csv", _to_csv_bytes(cp_headers, cp_rows))
        zf.writestr("tags.csv", _to_csv_bytes(tag_headers, tag_rows))
        zf.writestr("transaction_tags.csv", _to_csv_bytes(ttag_headers, ttag_rows))
        zf.writestr("transaction_splits.csv", _to_csv_bytes(split_headers, split_rows))
        zf.writestr("transaction_attachments.csv", _to_csv_bytes(att_headers, att_rows))
        zf.writestr("bills.csv", _to_csv_bytes(bill_headers, bill_rows))
        zf.writestr("recurring.csv", _to_csv_bytes(rec_headers, rec_rows))
        zf.writestr("category_rules.csv", _to_csv_bytes(rule_headers, rule_rows))
        for blob_path, blob in attachment_blobs:
            zf.writestr(blob_path, blob)

    zip_buf.seek(0)
    filename = f"finsure-backup-{date.today().isoformat()}.zip"
    return StreamingResponse(
        zip_buf,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── Import ────────────────────────────────────────────────────────────────────

class ImportBackupResult(BaseModel):
    accounts_imported: int = 0
    investments_imported: int = 0
    transactions_imported: int = 0
    transactions_skipped: int = 0
    counterparties_imported: int = 0
    counterparties_skipped: int = 0
    tags_imported: int = 0
    tags_skipped: int = 0
    transaction_tags_imported: int = 0
    transaction_tags_skipped: int = 0
    splits_imported: int = 0
    splits_skipped: int = 0
    attachments_imported: int = 0
    attachments_skipped: int = 0
    bills_imported: int = 0
    rules_imported: int = 0
    recurring_imported: int = 0
    recurring_skipped: int = 0


def _read_csv_rows(zf: zipfile.ZipFile, name: str) -> list[dict[str, str]]:
    if name not in zf.namelist():
        return []
    raw_bytes = _read_zip_entry_limited(zf, name, _MAX_CSV_ENTRY_BYTES)
    if raw_bytes is None:
        return []
    try:
        raw = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        return []
    rows: list[dict[str, str]] = []
    for row in csv.DictReader(io.StringIO(raw)):
        clean = {
            k: _strip_csv_guard(v)
            for k, v in row.items()
            if k is not None
        }
        rows.append(clean)
    return rows


@router.post("/import", response_model=ImportBackupResult)
async def import_zip(db: DB, person_id: PersonID, file: UploadFile = File(...)):
    data = await file.read()
    if len(data) > _MAX_ZIP_BYTES:
        raise HTTPException(status_code=413, detail="Backup ZIP exceeds 50 MB limit")

    try:
        zf = zipfile.ZipFile(io.BytesIO(data), mode="r")
    except zipfile.BadZipFile:
        raise HTTPException(status_code=422, detail="File is not a valid ZIP backup archive")

    res = ImportBackupResult()
    id_map: dict[str, UUID] = {}
    written_blob_paths: list[Path] = []

    try:
        with zf:
            # 1. Holdings (accounts + investments) — match existing by (holding_type, nickname) to stay idempotent.
            existing_holdings = (
                await db.execute(select(Holding).where(Holding.person_id == person_id))
            ).scalars().all()
            by_key = {(h.holding_type, h.nickname.lower()): h.id for h in existing_holdings}

            for csv_name, is_inv in [("accounts.csv", False), ("investments.csv", True)]:
                for row in _read_csv_rows(zf, csv_name):
                    old_id = (row.get("id") or "").strip()
                    htype = (row.get("holding_type") or "savings_account").strip()
                    nickname = (row.get("nickname") or "").strip()
                    if not nickname:
                        continue
                    key = (htype, nickname.lower())
                    if key in by_key:
                        if old_id:
                            id_map[old_id] = by_key[key]
                        continue
                    meta = {}
                    if row.get("metadata_json"):
                        try:
                            parsed_meta = json.loads(row["metadata_json"])
                            meta = parsed_meta if isinstance(parsed_meta, dict) else {}
                        except Exception:
                            meta = {}
                    h = Holding(
                        id=uuid4(),
                        person_id=person_id,
                        holding_type=htype,
                        nickname=nickname,
                        institution=row.get("institution") or None,
                        currency=(row.get("currency") or "INR")[:3],
                        is_asset=_parse_bool(row.get("is_asset"), True),
                        is_active=_parse_bool(row.get("is_active"), True),
                        metadata_=meta,
                    )
                    db.add(h)
                    await db.flush()
                    by_key[key] = h.id
                    if old_id:
                        id_map[old_id] = h.id
                    bal_str = (row.get("current_balance") or "").strip()
                    as_of_str = (row.get("balance_as_of") or "").strip()
                    if bal_str:
                        try:
                            as_of = date.fromisoformat(as_of_str) if as_of_str else date.today()
                            await upsert_holding_valuation(
                                db, h.id, as_of, Decimal(bal_str), source="manual"
                            )
                        except Exception:
                            pass
                    if is_inv:
                        res.investments_imported += 1
                    else:
                        res.accounts_imported += 1

            # 2. Counterparties — before transactions so counterparty_id resolves.
            cp_id_map: dict[str, UUID] = {}
            existing_cps = (
                await db.execute(select(Counterparty).where(Counterparty.person_id == person_id))
            ).scalars().all()
            cp_by_name = {c.name.lower(): c.id for c in existing_cps}
            for row in _read_csv_rows(zf, "counterparties.csv"):
                old_id = (row.get("id") or "").strip()
                name = (row.get("name") or "").strip()
                if not name:
                    res.counterparties_skipped += 1
                    continue
                name_key = name.lower()
                if name_key in cp_by_name:
                    if old_id:
                        cp_id_map[old_id] = cp_by_name[name_key]
                    res.counterparties_skipped += 1
                    continue
                cp = Counterparty(
                    id=uuid4(),
                    person_id=person_id,
                    name=name,
                    relationship=(row.get("relationship") or "").strip() or None,
                )
                db.add(cp)
                await db.flush()
                cp_by_name[name_key] = cp.id
                if old_id:
                    cp_id_map[old_id] = cp.id
                res.counterparties_imported += 1

            # 3. Tags — before transaction_tags.
            tag_id_map: dict[str, UUID] = {}
            existing_tags = (
                await db.execute(select(Tag).where(Tag.person_id == person_id))
            ).scalars().all()
            tag_by_name = {t.name.lower(): t.id for t in existing_tags}
            for row in _read_csv_rows(zf, "tags.csv"):
                old_id = (row.get("id") or "").strip()
                name = (row.get("name") or "").strip().lstrip("#")
                if not name:
                    res.tags_skipped += 1
                    continue
                name_key = name.lower()
                if name_key in tag_by_name:
                    if old_id:
                        tag_id_map[old_id] = tag_by_name[name_key]
                    res.tags_skipped += 1
                    continue
                tag = Tag(
                    id=uuid4(),
                    person_id=person_id,
                    name=name[:60],
                    color=((row.get("color") or "").strip() or None),
                )
                if tag.color:
                    tag.color = tag.color[:20]
                db.add(tag)
                await db.flush()
                tag_by_name[name_key] = tag.id
                if old_id:
                    tag_id_map[old_id] = tag.id
                res.tags_imported += 1

            # 4. Transactions — dedup by source_row_hash; map old txn ids (including
            # duplicates -> existing row) so child rows attach idempotently.
            # source_row_hash is globally unique, so a backup restored into a
            # *different* person falls back to a hash scoped to the new account.
            all_hashes = (
                await db.execute(
                    select(Transaction.source_row_hash, Transaction.id, Transaction.person_id)
                )
            ).all()
            existing_hash_to_id: dict[str, UUID] = {
                h: tid for h, tid, pid in all_hashes if pid == person_id
            }
            other_person_hashes = {h for h, _tid, pid in all_hashes if pid != person_id}
            txn_id_map: dict[str, UUID] = {}
            for row in _read_csv_rows(zf, "transactions.csv"):
                acct_id = id_map.get((row.get("account_id") or "").strip())
                if not acct_id:
                    res.transactions_skipped += 1
                    continue
                try:
                    tdate = date.fromisoformat((row.get("txn_date") or "").strip())
                    amt = Decimal((row.get("amount") or "").strip())
                except Exception:
                    res.transactions_skipped += 1
                    continue
                desc = row.get("description_raw", "")
                old_id = (row.get("id") or "").strip()
                # Prefer the stored ingest hash (preserves balance-inclusive hashes
                # for statement rows); older backups fall back to the canonical hash.
                row_hash = (row.get("source_row_hash") or "").strip() or compute_source_row_hash(
                    acct_id, tdate, amt, desc
                )
                if row_hash in existing_hash_to_id:
                    res.transactions_skipped += 1
                    if old_id:
                        txn_id_map[old_id] = existing_hash_to_id[row_hash]
                    continue
                if row_hash in other_person_hashes:
                    # Restoring another profile's backup into this person would
                    # violate the global unique index — re-derive a local hash.
                    row_hash = compute_source_row_hash(acct_id, tdate, amt, desc)
                    if row_hash in existing_hash_to_id:
                        res.transactions_skipped += 1
                        if old_id:
                            txn_id_map[old_id] = existing_hash_to_id[row_hash]
                        continue
                try:
                    ttype = TxnType(row.get("txn_type", "standard"))
                except ValueError:
                    ttype = TxnType.standard
                nature = row.get("nature") or None
                if nature not in VALID_NATURES:
                    nature = None
                cp_old_id = (row.get("counterparty_id") or "").strip()
                cp_id = cp_id_map.get(cp_old_id) if (nature and cp_old_id) else None
                new_txn_id = uuid4()
                txn = Transaction(
                    id=new_txn_id,
                    person_id=person_id,
                    account_id=acct_id,
                    txn_date=tdate,
                    txn_time=_parse_time(row.get("txn_time")),
                    amount=amt,
                    fx_currency=row.get("fx_currency") or None,
                    fx_amount=_parse_decimal(row.get("fx_amount")),
                    fx_inr_amount=_parse_decimal(row.get("fx_inr_amount")),
                    txn_type=ttype,
                    description_raw=desc,
                    merchant_clean=row.get("merchant_clean") or None,
                    txn_ref=row.get("txn_ref") or None,
                    category=row.get("category") or None,
                    user_category=row.get("user_category") or None,
                    subcategory=row.get("subcategory") or None,
                    user_subcategory=row.get("user_subcategory") or None,
                    notes=row.get("notes") or None,
                    nature=nature,
                    counterparty_id=cp_id,
                    source=row.get("source") or "backup",
                    confidence=row.get("confidence") or "confirmed",
                    is_pending=_parse_bool(row.get("is_pending"), False),
                    observation_count=max(1, _parse_int(row.get("observation_count"), 1)),
                    needs_review=_parse_bool(row.get("needs_review"), False),
                    source_row_hash=row_hash,
                )
                db.add(txn)
                existing_hash_to_id[row_hash] = new_txn_id
                if old_id:
                    txn_id_map[old_id] = new_txn_id
                res.transactions_imported += 1

            await db.flush()

            # 5. Bills — skip exact (biller, due_date, amount_due) matches.
            existing_bills = {
                (b.biller.lower(), str(b.due_date), str(b.amount_due))
                for b in (await db.execute(select(Bill).where(Bill.person_id == person_id))).scalars().all()
            }
            for row in _read_csv_rows(zf, "bills.csv"):
                biller = (row.get("biller") or "").strip()
                due_str = (row.get("due_date") or "").strip()
                amt_str = (row.get("amount_due") or "").strip()
                if not biller or not due_str or not amt_str:
                    continue
                key = (biller.lower(), due_str, amt_str)
                if key in existing_bills:
                    continue
                try:
                    due_d = date.fromisoformat(due_str)
                    amt_d = Decimal(amt_str)
                except Exception:
                    continue
                acct_id = id_map.get((row.get("account_id") or "").strip()) if row.get("account_id") else None
                db.add(Bill(
                    id=uuid4(),
                    person_id=person_id,
                    kind=row.get("kind") or "utility",
                    category=row.get("category") or None,
                    biller=biller,
                    account_id=acct_id,
                    amount_due=amt_d,
                    min_due=_parse_decimal(row.get("min_due")),
                    due_date=due_d,
                    statement_period=row.get("statement_period") or None,
                    status=row.get("status") or "open",
                    source=row.get("source") or "backup",
                ))
                existing_bills.add(key)
                res.bills_imported += 1

            # 6. Category Rules — skip duplicate (pattern.lower(), pattern_type)
            # for legacy rows; v3 rows carry conditions/actions so dedupe on the
            # canonical JSON signature when present.
            existing_rules = {
                (r.pattern.lower(), r.pattern_type)
                for r in (await db.execute(select(CategoryRule).where(CategoryRule.person_id == person_id))).scalars().all()
            }
            existing_rule_sigs = set()
            for existing_rule in (
                await db.execute(select(CategoryRule).where(CategoryRule.person_id == person_id))
            ).scalars().all():
                from api.services import rules_engine

                existing_rule_sigs.add(
                    str(rules_engine.rule_conditions(existing_rule))
                    + "|" + str(rules_engine.rule_actions(existing_rule))
                )
            for row in _read_csv_rows(zf, "category_rules.csv"):
                pattern = (row.get("pattern") or "").strip()
                ptype = (row.get("pattern_type") or "contains").strip()
                cat = (row.get("category") or "").strip()
                conditions = None
                actions = None
                if (row.get("conditions") or "").strip():
                    try:
                        conditions = json.loads(row["conditions"])
                    except (ValueError, TypeError):
                        conditions = None
                if (row.get("actions") or "").strip():
                    try:
                        actions = json.loads(row["actions"])
                    except (ValueError, TypeError):
                        actions = None
                if conditions is not None or actions is not None:
                    sig = str(conditions or {}) + "|" + str(actions or [])
                    if sig in existing_rule_sigs:
                        continue
                    existing_rule_sigs.add(sig)
                elif not pattern or not cat or (pattern.lower(), ptype) in existing_rules:
                    continue
                db.add(CategoryRule(
                    id=uuid4(),
                    person_id=person_id,
                    source="user",
                    pattern=pattern,
                    pattern_type=ptype if ptype in ("contains", "exact", "regex") else "contains",
                    merchant_clean=row.get("merchant_clean") or None,
                    category=cat,
                    subcategory=row.get("subcategory") or None,
                    amount_min=_parse_decimal(row.get("amount_min")),
                    amount_max=_parse_decimal(row.get("amount_max")),
                    amount_exact=_parse_decimal(row.get("amount_exact")),
                    label=(row.get("label") or "").strip() or None,
                    position=_parse_int(row.get("position"), 0),
                    conditions=conditions,
                    actions=actions,
                    priority=_parse_int(row.get("priority"), 0),
                    is_active=_parse_bool(row.get("is_active"), True),
                ))
                existing_rules.add((pattern.lower(), ptype))
                res.rules_imported += 1

            # 7. Recurring series — dedup by (person_id, merchant_key); v1 rows
            # without merchant_key are skipped safely.
            existing_rec_keys = {
                r.merchant_key
                for r in (
                    await db.execute(
                        select(RecurringSeries).where(RecurringSeries.person_id == person_id)
                    )
                ).scalars().all()
            }
            for row in _read_csv_rows(zf, "recurring.csv"):
                merchant_key = (row.get("merchant_key") or "").strip()
                if not merchant_key:
                    res.recurring_skipped += 1
                    continue
                if merchant_key in existing_rec_keys:
                    res.recurring_skipped += 1
                    continue
                typical_amount = _parse_decimal(row.get("typical_amount"))
                if typical_amount is None:
                    res.recurring_skipped += 1
                    continue
                status = (row.get("status") or "active").strip() or "active"
                if status not in ("active", "candidate", "confirmed", "rejected", "dismissed"):
                    status = "active"
                series = RecurringSeries(
                    id=uuid4(),
                    person_id=person_id,
                    merchant_key=merchant_key,
                    merchant_label=(row.get("merchant_label") or merchant_key).strip() or merchant_key,
                    kind=(row.get("kind") or "OTHER").strip() or "OTHER",
                    cadence=(row.get("cadence") or "monthly").strip() or "monthly",
                    confidence=(row.get("confidence") or "medium").strip() or "medium",
                    status=status,
                    typical_amount=typical_amount,
                    amount_varies=_parse_bool(row.get("amount_varies"), False),
                    occurrences=_parse_int(row.get("occurrences"), 0),
                    months_seen=_parse_int(row.get("months_seen"), 0),
                    median_gap_days=(
                        _parse_int(row.get("median_gap_days"), 0)
                        if (row.get("median_gap_days") or "").strip() else None
                    ),
                    first_seen=_parse_date(row.get("first_seen")),
                    last_seen=_parse_date(row.get("last_seen")),
                    next_expected=_parse_date(row.get("next_expected")),
                    suggested_category=row.get("suggested_category") or None,
                    llm_verdict=row.get("llm_verdict") or None,
                    llm_reason=row.get("llm_reason") or None,
                )
                db.add(series)
                existing_rec_keys.add(merchant_key)
                res.recurring_imported += 1

            # 8. Transaction splits — after transactions; skip groups whose target
            # already has splits; require split sum == abs(txn.amount) ± 0.01.
            existing_split_txn_ids = set(
                (
                    await db.execute(
                        select(TransactionSplit.transaction_id)
                        .join(Transaction, Transaction.id == TransactionSplit.transaction_id)
                        .where(Transaction.person_id == person_id)
                    )
                ).scalars().all()
            )
            txn_amounts: dict[UUID, Decimal] = {
                tid: Decimal(str(amt))
                for tid, amt in (
                    await db.execute(
                        select(Transaction.id, Transaction.amount)
                        .where(Transaction.person_id == person_id)
                    )
                ).all()
            }
            split_groups: dict[str, list[dict[str, str]]] = {}
            for row in _read_csv_rows(zf, "transaction_splits.csv"):
                old_txn_id = (row.get("transaction_id") or "").strip()
                if not old_txn_id:
                    res.splits_skipped += 1
                    continue
                split_groups.setdefault(old_txn_id, []).append(row)

            for old_txn_id, group_rows in split_groups.items():
                target_txn_id = txn_id_map.get(old_txn_id)
                if target_txn_id is None or target_txn_id not in txn_amounts:
                    res.splits_skipped += len(group_rows)
                    continue
                if target_txn_id in existing_split_txn_ids:
                    res.splits_skipped += len(group_rows)
                    continue
                parsed_splits: list[tuple[Decimal, str, str | None, str | None]] = []
                valid = True
                for row in group_rows:
                    amt = _parse_decimal(row.get("amount"))
                    cat = (row.get("category") or "").strip()
                    if amt is None or not cat:
                        valid = False
                        break
                    parsed_splits.append((
                        amt, cat, row.get("subcategory") or None, row.get("notes") or None,
                    ))
                if not valid or not _validate_split_sum(
                    [s[0] for s in parsed_splits], abs(txn_amounts[target_txn_id])
                ):
                    res.splits_skipped += len(group_rows)
                    continue
                for amt, cat, subcat, notes in parsed_splits:
                    db.add(TransactionSplit(
                        id=uuid4(),
                        transaction_id=target_txn_id,
                        amount=amt,
                        category=cat,
                        subcategory=subcat,
                        notes=notes,
                    ))
                    res.splits_imported += 1
                existing_split_txn_ids.add(target_txn_id)

            # 9. Transaction tags — remap ids, on_conflict_do_nothing.
            existing_ttag_pairs = {
                (tid, tag_id)
                for tid, tag_id in (
                    await db.execute(
                        select(TransactionTag.transaction_id, TransactionTag.tag_id)
                        .join(Transaction, Transaction.id == TransactionTag.transaction_id)
                        .where(Transaction.person_id == person_id)
                    )
                ).all()
            }
            new_ttag_pairs: list[tuple[UUID, UUID]] = []
            for row in _read_csv_rows(zf, "transaction_tags.csv"):
                target_txn_id = txn_id_map.get((row.get("transaction_id") or "").strip())
                target_tag_id = tag_id_map.get((row.get("tag_id") or "").strip())
                if target_txn_id is None or target_tag_id is None:
                    res.transaction_tags_skipped += 1
                    continue
                pair = (target_txn_id, target_tag_id)
                if pair in existing_ttag_pairs:
                    res.transaction_tags_skipped += 1
                    continue
                existing_ttag_pairs.add(pair)
                new_ttag_pairs.append(pair)
            if new_ttag_pairs:
                await db.execute(
                    pg_insert(TransactionTag)
                    .values([
                        {"transaction_id": tid, "tag_id": tag_id}
                        for tid, tag_id in new_ttag_pairs
                    ])
                    .on_conflict_do_nothing()
                )
                res.transaction_tags_imported += len(new_ttag_pairs)

            # 10. Attachments — blobs written under documents_dir/txn_attachments/
            # <person>/<new_uuid><ext>; CSV paths are never trusted.
            existing_att_keys = {
                (a.transaction_id, a.filename, a.file_size)
                for a in (
                    await db.execute(
                        select(TransactionAttachment).where(
                            TransactionAttachment.person_id == person_id
                        )
                    )
                ).scalars().all()
            }
            total_attachment_bytes = 0
            attachment_dir: Path | None = None
            for row in _read_csv_rows(zf, "transaction_attachments.csv"):
                target_txn_id = txn_id_map.get((row.get("transaction_id") or "").strip())
                if target_txn_id is None:
                    res.attachments_skipped += 1
                    continue
                safe_name_info = _safe_attachment_filename(row.get("filename"))
                if safe_name_info is None:
                    res.attachments_skipped += 1
                    continue
                safe_name, ext = safe_name_info
                expected_entry = _expected_blob_entry(row.get("id"), row.get("blob_path"))
                if expected_entry is None:
                    res.attachments_skipped += 1
                    continue
                blob = _read_zip_entry_limited(zf, expected_entry, _MAX_ATTACHMENT_BYTES)
                if blob is None:
                    res.attachments_skipped += 1
                    continue
                if total_attachment_bytes + len(blob) > _MAX_TOTAL_ATTACHMENT_BYTES:
                    res.attachments_skipped += 1
                    continue
                dedup_key = (target_txn_id, safe_name, len(blob))
                if dedup_key in existing_att_keys:
                    res.attachments_skipped += 1
                    continue
                if attachment_dir is None:
                    base_docs = _documents_base_dir()
                    candidate = base_docs / "txn_attachments" / str(person_id)
                    candidate.mkdir(parents=True, exist_ok=True)
                    attachment_dir = candidate.resolve()
                dest = (attachment_dir / f"{uuid4()}{ext}").resolve()
                if not _is_within(attachment_dir, dest):
                    res.attachments_skipped += 1
                    continue
                try:
                    dest.write_bytes(blob)
                except OSError:
                    res.attachments_skipped += 1
                    continue
                written_blob_paths.append(dest)
                total_attachment_bytes += len(blob)
                content_type = (row.get("content_type") or "application/octet-stream").strip()
                db.add(TransactionAttachment(
                    id=uuid4(),
                    person_id=person_id,
                    transaction_id=target_txn_id,
                    filename=safe_name,
                    content_type=(content_type or "application/octet-stream")[:120],
                    file_size=len(blob),
                    storage_path=str(dest),
                ))
                existing_att_keys.add(dedup_key)
                res.attachments_imported += 1

        await db.commit()
    except Exception:
        try:
            await db.rollback()
        except Exception:
            pass
        for path in written_blob_paths:
            try:
                path.unlink(missing_ok=True)
            except Exception:
                pass
        raise

    return res
