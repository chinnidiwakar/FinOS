"""
Full personal data export & restore (ZIP backup).

GET  /v1/export/zip    → Streams a formula-safe ZIP archive containing all
                         personal accounts, investments, transactions, bills,
                         recurring series, category rules, and manifest.json.
                         Never exports passwords, OAuth tokens, or API keys.

POST /v1/export/import → Restores a ZIP produced by /v1/export/zip into the
                         authenticated user's profile. Idempotent: remaps old
                         IDs to new UUIDs and skips rows that already exist.
"""

from __future__ import annotations

import csv
import io
import json
import zipfile
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select

from api.core.deps import DB, PersonID
from api.models.bills import Bill
from api.models.holdings import Holding
from api.models.recurring import RecurringSeries
from api.models.transactions import CategoryRule, Transaction, TxnType
from api.repos.holdings import get_latest_valuations, upsert_holding_valuation
from api.repos.transactions import compute_source_row_hash

router = APIRouter()

_INVESTMENT_TYPES = {"stock", "etf", "mutual_fund", "us_stock", "ppf", "nps", "epf", "gold", "fd"}
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_MAX_ZIP_BYTES = 50 * 1024 * 1024  # 50 MB guard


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


def _strip_csv_guard(val: str) -> str:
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
    ]
    txn_rows = [
        [
            str(t.id), str(t.account_id), str(t.txn_date), str(t.amount),
            t.fx_currency, str(t.fx_amount) if t.fx_amount is not None else "",
            str(t.fx_inr_amount) if t.fx_inr_amount is not None else "",
            t.txn_type, t.description_raw, t.merchant_clean, t.txn_ref,
            t.category, t.user_category, t.notes, t.source, t.confidence, t.is_pending,
            t.source_row_hash or "",
        ]
        for t in txns
    ]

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
    ]
    rec_rows = [
        [
            str(r.id), r.merchant_label, r.kind, r.cadence, r.status,
            str(r.typical_amount), r.suggested_category,
            str(r.next_expected) if r.next_expected else "",
        ]
        for r in recurring
    ]

    rule_headers = [
        "id", "pattern", "pattern_type", "merchant_clean", "category",
        "subcategory", "priority", "is_active",
    ]
    rule_rows = [
        [
            str(r.id), r.pattern, r.pattern_type, r.merchant_clean,
            r.category, r.subcategory, r.priority, r.is_active,
        ]
        for r in rules
    ]

    manifest = {
        "schema_version": 1,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "counts": {
            "accounts": len(acct_rows),
            "investments": len(inv_rows),
            "transactions": len(txn_rows),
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
        zf.writestr("bills.csv", _to_csv_bytes(bill_headers, bill_rows))
        zf.writestr("recurring.csv", _to_csv_bytes(rec_headers, rec_rows))
        zf.writestr("category_rules.csv", _to_csv_bytes(rule_headers, rule_rows))

    zip_buf.seek(0)
    filename = f"finsure-backup-{date.today().isoformat()}.zip"
    return StreamingResponse(
        zip_buf,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


class ImportBackupResult(BaseModel):
    accounts_imported: int = 0
    investments_imported: int = 0
    transactions_imported: int = 0
    transactions_skipped: int = 0
    bills_imported: int = 0
    rules_imported: int = 0


def _read_csv_rows(zf: zipfile.ZipFile, name: str) -> list[dict[str, str]]:
    if name not in zf.namelist():
        return []
    raw = zf.read(name).decode("utf-8-sig")
    return [{k: _strip_csv_guard(v) for k, v in row.items()} for row in csv.DictReader(io.StringIO(raw))]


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

    with zf:
        # 1. Holdings (accounts + investments) — match existing by (holding_type, nickname) to stay idempotent.
        existing_holdings = (
            await db.execute(select(Holding).where(Holding.person_id == person_id))
        ).scalars().all()
        by_key = {(h.holding_type, h.nickname.lower()): h.id for h in existing_holdings}

        for csv_name, is_inv in [("accounts.csv", False), ("investments.csv", True)]:
            for row in _read_csv_rows(zf, csv_name):
                old_id = row.get("id", "").strip()
                htype = row.get("holding_type", "savings_account").strip()
                nickname = row.get("nickname", "").strip()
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
                        meta = json.loads(row["metadata_json"])
                    except Exception:
                        meta = {}
                h = Holding(
                    id=uuid4(),
                    person_id=person_id,
                    holding_type=htype,
                    nickname=nickname,
                    institution=row.get("institution") or None,
                    currency=row.get("currency") or "INR",
                    is_asset=row.get("is_asset", "true").lower() == "true",
                    is_active=row.get("is_active", "true").lower() == "true",
                    metadata_=meta,
                )
                db.add(h)
                await db.flush()
                by_key[key] = h.id
                if old_id:
                    id_map[old_id] = h.id
                bal_str = row.get("current_balance", "").strip()
                as_of_str = row.get("balance_as_of", "").strip()
                if bal_str:
                    try:
                        as_of = date.fromisoformat(as_of_str) if as_of_str else date.today()
                        await upsert_holding_valuation(db, h.id, as_of, Decimal(bal_str), source="manual")
                    except Exception:
                        pass
                if is_inv:
                    res.investments_imported += 1
                else:
                    res.accounts_imported += 1

        # 2. Transactions — dedup by source_row_hash so re-importing never duplicates.
        existing_hashes = set(
            (
                await db.execute(select(Transaction.source_row_hash).where(Transaction.person_id == person_id))
            ).scalars().all()
        )
        for row in _read_csv_rows(zf, "transactions.csv"):
            acct_id = id_map.get(row.get("account_id", "").strip())
            if not acct_id:
                res.transactions_skipped += 1
                continue
            try:
                tdate = date.fromisoformat(row["txn_date"].strip())
                amt = Decimal(row["amount"].strip())
            except Exception:
                res.transactions_skipped += 1
                continue
            desc = row.get("description_raw", "")
            # Prefer the stored ingest hash (preserves balance-inclusive hashes
            # for statement rows); older backups fall back to the canonical hash.
            row_hash = row.get("source_row_hash", "").strip() or compute_source_row_hash(
                acct_id, tdate, amt, desc
            )
            if row_hash in existing_hashes:
                res.transactions_skipped += 1
                continue
            existing_hashes.add(row_hash)
            try:
                ttype = TxnType(row.get("txn_type", "standard"))
            except ValueError:
                ttype = TxnType.standard
            txn = Transaction(
                id=uuid4(),
                person_id=person_id,
                account_id=acct_id,
                txn_date=tdate,
                amount=amt,
                fx_currency=row.get("fx_currency") or None,
                fx_amount=Decimal(row["fx_amount"]) if row.get("fx_amount") else None,
                fx_inr_amount=Decimal(row["fx_inr_amount"]) if row.get("fx_inr_amount") else None,
                txn_type=ttype,
                description_raw=desc,
                merchant_clean=row.get("merchant_clean") or None,
                txn_ref=row.get("txn_ref") or None,
                category=row.get("category") or None,
                user_category=row.get("user_category") or None,
                notes=row.get("notes") or None,
                source=row.get("source") or "backup",
                confidence=row.get("confidence") or "confirmed",
                is_pending=row.get("is_pending", "false").lower() == "true",
                source_row_hash=row_hash,
            )
            db.add(txn)
            res.transactions_imported += 1

        # 3. Bills — skip exact (biller, due_date, amount_due) matches.
        existing_bills = {
            (b.biller.lower(), str(b.due_date), str(b.amount_due))
            for b in (await db.execute(select(Bill).where(Bill.person_id == person_id))).scalars().all()
        }
        for row in _read_csv_rows(zf, "bills.csv"):
            biller = row.get("biller", "").strip()
            due_str = row.get("due_date", "").strip()
            amt_str = row.get("amount_due", "").strip()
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
            acct_id = id_map.get(row.get("account_id", "").strip()) if row.get("account_id") else None
            db.add(Bill(
                id=uuid4(),
                person_id=person_id,
                kind=row.get("kind") or "utility",
                category=row.get("category") or None,
                biller=biller,
                account_id=acct_id,
                amount_due=amt_d,
                min_due=Decimal(row["min_due"]) if row.get("min_due") else None,
                due_date=due_d,
                statement_period=row.get("statement_period") or None,
                status=row.get("status") or "open",
                source=row.get("source") or "backup",
            ))
            existing_bills.add(key)
            res.bills_imported += 1

        # 4. Category Rules — skip duplicate (pattern.lower(), pattern_type).
        existing_rules = {
            (r.pattern.lower(), r.pattern_type)
            for r in (await db.execute(select(CategoryRule).where(CategoryRule.person_id == person_id))).scalars().all()
        }
        for row in _read_csv_rows(zf, "category_rules.csv"):
            pattern = row.get("pattern", "").strip()
            ptype = row.get("pattern_type", "contains").strip()
            cat = row.get("category", "").strip()
            if not pattern or not cat or (pattern.lower(), ptype) in existing_rules:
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
                priority=int(row.get("priority") or 0),
                is_active=row.get("is_active", "true").lower() == "true",
            ))
            existing_rules.add((pattern.lower(), ptype))
            res.rules_imported += 1

    await db.commit()
    return res
