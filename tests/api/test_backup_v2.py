"""ZIP backup schema v2: pure validation helpers + DB round-trip/v1-compat cases."""

import io
import json
import uuid
import zipfile
from datetime import date, time
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi import UploadFile
from sqlalchemy import func, select

from api.core.config import settings
from api.models.bills import Bill
from api.models.counterparties import Counterparty
from api.models.holdings import Holding
from api.models.persons import Person
from api.models.planning import Tag, TransactionAttachment, TransactionTag
from api.models.recurring import RecurringSeries
from api.models.transactions import CategoryRule, Transaction, TransactionSplit, TxnType
from api.routes.v1.export import (
    ImportBackupResult,
    _expected_blob_entry,
    _parse_bool,
    _parse_int,
    _parse_time,
    _read_zip_entry_limited,
    _safe_attachment_filename,
    _validate_split_sum,
    export_zip,
    import_zip,
)


# ── pure helpers ──────────────────────────────────────────────────────────────

def test_parse_scalars():
    assert _parse_bool("true") is True
    assert _parse_bool("1") is True
    assert _parse_bool("no") is False
    assert _parse_bool(None, default=True) is True
    assert _parse_int("42") == 42
    assert _parse_int("", default=7) == 7
    assert _parse_int("bogus", default=3) == 3
    assert _parse_time("10:30") == time(10, 30)
    assert _parse_time("10:30:15") == time(10, 30, 15)
    assert _parse_time("nope") is None
    assert _parse_time("") is None


def test_safe_attachment_filename_rejects_traversal_and_bad_ext():
    assert _safe_attachment_filename("receipt.PDF") == ("receipt.pdf", ".pdf")
    assert _safe_attachment_filename("../../etc/passwd") is None
    assert _safe_attachment_filename("..\\..\\evil.exe") is None
    assert _safe_attachment_filename("C:\\Users\\me\\invoice.png") == ("invoice.png", ".png")
    assert _safe_attachment_filename("") is None
    assert _safe_attachment_filename("..") is None
    long_name = "a" * 400 + ".pdf"
    safe = _safe_attachment_filename(long_name)
    assert safe is not None
    assert len(safe[0]) <= 255
    assert safe[0].endswith(".pdf")


def test_validate_split_sum_tolerance_and_positive_amounts():
    assert _validate_split_sum([Decimal("600"), Decimal("400")], Decimal("1000")) is True
    assert _validate_split_sum([Decimal("600"), Decimal("399.99")], Decimal("1000")) is True
    assert _validate_split_sum([Decimal("600"), Decimal("300")], Decimal("1000")) is False
    assert _validate_split_sum([Decimal("1000")], Decimal("1000")) is True
    assert _validate_split_sum([Decimal("1200"), Decimal("-200")], Decimal("1000")) is False
    assert _validate_split_sum([], Decimal("1000")) is False


def test_expected_blob_entry_only_accepts_matching_uuid_path():
    att_id = str(uuid.uuid4())
    assert _expected_blob_entry(att_id, f"attachments/{att_id}") == f"attachments/{att_id}"
    assert _expected_blob_entry(att_id, "../../etc/passwd") is None
    assert _expected_blob_entry(att_id, f"/attachments/{att_id}") is None
    assert _expected_blob_entry("../not-a-uuid", "../not-a-uuid") is None
    assert _expected_blob_entry(att_id, "") is None


def test_read_zip_entry_limited_caps_decompressed_size():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("small.txt", b"hello")
        zf.writestr("big.txt", b"a" * 2000)
        zf.writestr("../escape.txt", b"nope")
    with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as zf:
        assert _read_zip_entry_limited(zf, "small.txt", 10) == b"hello"
        assert _read_zip_entry_limited(zf, "big.txt", 10) is None
        assert _read_zip_entry_limited(zf, "missing.txt", 100) is None
        # Traversal names are never opened by callers; also not resolved to disk.
        assert _read_zip_entry_limited(zf, "../escape.txt", 100) == b"nope"


def test_import_result_counters_default_zero():
    res = ImportBackupResult()
    assert res.counterparties_imported == 0
    assert res.tags_imported == 0
    assert res.recurring_imported == 0
    assert res.splits_imported == 0
    assert res.attachments_imported == 0


# ── DB round-trip ─────────────────────────────────────────────────────────────

def _zip_bytes(entries: dict[str, str | bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return buf.getvalue()


async def _upload(blob: bytes) -> UploadFile:
    return UploadFile(file=io.BytesIO(blob), filename="backup.zip")


async def _zip_body(db, person_id) -> bytes:
    resp = await export_zip(db, person_id)
    chunks = []
    async for chunk in resp.body_iterator:
        chunks.append(chunk if isinstance(chunk, bytes) else chunk.encode())
    return b"".join(chunks)


@pytest.mark.asyncio
async def test_roundtrip_imports_everything_and_is_idempotent(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "documents_dir", str(tmp_path))

    src = Person(id=uuid.uuid4(), name="Source")
    db_session.add(src)
    holding = Holding(
        id=uuid.uuid4(), person_id=src.id, holding_type="savings_account",
        nickname="HDFC Savings", institution="HDFC", currency="INR",
        is_asset=True, metadata_={"account_number": "1234567890"},
    )
    db_session.add(holding)
    cp = Counterparty(id=uuid.uuid4(), person_id=src.id, name="Alice", relationship="friend")
    db_session.add(cp)
    tag = Tag(id=uuid.uuid4(), person_id=src.id, name="Trip", color="#abc")
    db_session.add(tag)
    await db_session.flush()

    txn_nature = Transaction(
        id=uuid.uuid4(), account_id=holding.id, person_id=src.id,
        txn_date=date(2026, 4, 5), txn_time=time(10, 30),
        amount=Decimal("-500.00"), txn_type=TxnType.standard,
        description_raw="Lent to Alice", category="Shopping",
        subcategory="Online", nature="lending", counterparty_id=cp.id,
        observation_count=2, needs_review=True,
        source="statement", source_row_hash=uuid.uuid4().hex,
    )
    txn_split = Transaction(
        id=uuid.uuid4(), account_id=holding.id, person_id=src.id,
        txn_date=date(2026, 4, 6), amount=Decimal("-1000.00"),
        txn_type=TxnType.standard, description_raw="Amazon order",
        category="Shopping", source="statement", source_row_hash=uuid.uuid4().hex,
    )
    db_session.add_all([txn_nature, txn_split])
    await db_session.flush()
    db_session.add_all([
        TransactionTag(transaction_id=txn_nature.id, tag_id=tag.id),
        TransactionSplit(
            id=uuid.uuid4(), transaction_id=txn_split.id, amount=Decimal("600.00"),
            category="Groceries",
        ),
        TransactionSplit(
            id=uuid.uuid4(), transaction_id=txn_split.id, amount=Decimal("400.00"),
            category="Electronics",
        ),
        Bill(
            id=uuid.uuid4(), person_id=src.id, kind="utility", biller="Electric Co",
            account_id=holding.id, amount_due=Decimal("1200"), due_date=date(2026, 5, 1),
            status="open", source="backup",
        ),
        CategoryRule(
            id=uuid.uuid4(), person_id=src.id, source="user", pattern="swiggy",
            pattern_type="contains", category="Food & Dining", priority=5,
        ),
        RecurringSeries(
            id=uuid.uuid4(), person_id=src.id, merchant_key="netflix",
            merchant_label="Netflix", kind="CARD", cadence="monthly",
            confidence="high", status="active", typical_amount=Decimal("649"),
            amount_varies=False, occurrences=12, months_seen=12,
            median_gap_days=30, first_seen=date(2025, 1, 1),
            last_seen=date(2026, 1, 1), next_expected=date(2026, 2, 1),
            llm_verdict="recurring", llm_reason="monthly card charge",
        ),
    ])
    att_dir = tmp_path / "txn_attachments" / str(src.id)
    att_dir.mkdir(parents=True)
    blob_path = att_dir / "receipt1.pdf"
    blob_path.write_bytes(b"%PDF-1.4 receipt bytes")
    db_session.add(TransactionAttachment(
        id=uuid.uuid4(), person_id=src.id, transaction_id=txn_nature.id,
        filename="receipt.pdf", content_type="application/pdf",
        file_size=len(b"%PDF-1.4 receipt bytes"), storage_path=str(blob_path),
    ))
    await db_session.commit()

    backup = await _zip_body(db_session, src.id)
    with zipfile.ZipFile(io.BytesIO(backup)) as zf:
        manifest = json.loads(zf.read("manifest.json"))
        assert manifest["schema_version"] == 2
        assert "counterparties.csv" in zf.namelist()
        assert "transaction_splits.csv" in zf.namelist()
        assert "transaction_attachments.csv" in zf.namelist()
        assert any(n.startswith("attachments/") for n in zf.namelist())

    dst = Person(id=uuid.uuid4(), name="Dest")
    db_session.add(dst)
    await db_session.commit()

    res = await import_zip(db_session, dst.id, file=await _upload(backup))
    assert res.accounts_imported == 1
    assert res.transactions_imported == 2
    assert res.counterparties_imported == 1
    assert res.tags_imported == 1
    assert res.splits_imported == 2
    assert res.attachments_imported == 1
    assert res.recurring_imported == 1
    assert res.bills_imported == 1
    assert res.rules_imported == 1
    assert res.transaction_tags_imported == 1

    new_txn = (
        await db_session.execute(
            select(Transaction).where(
                Transaction.person_id == dst.id, Transaction.description_raw == "Lent to Alice"
            )
        )
    ).scalar_one()
    assert new_txn.nature == "lending"
    assert new_txn.counterparty_id is not None
    assert new_txn.txn_time == time(10, 30)
    assert new_txn.subcategory == "Online"
    assert new_txn.observation_count == 2
    assert new_txn.needs_review is True

    new_cp = (
        await db_session.execute(select(Counterparty).where(Counterparty.person_id == dst.id))
    ).scalar_one()
    assert new_cp.name == "Alice" and new_txn.counterparty_id == new_cp.id

    new_tag = (
        await db_session.execute(select(Tag).where(Tag.person_id == dst.id))
    ).scalar_one()
    ttag_count = (
        await db_session.execute(
            select(func.count()).select_from(TransactionTag).where(
                TransactionTag.transaction_id == new_txn.id,
                TransactionTag.tag_id == new_tag.id,
            )
        )
    ).scalar_one()
    assert ttag_count == 1

    new_split_txn = (
        await db_session.execute(
            select(Transaction).where(
                Transaction.person_id == dst.id, Transaction.description_raw == "Amazon order"
            )
        )
    ).scalar_one()
    split_rows = (
        await db_session.execute(
            select(TransactionSplit).where(TransactionSplit.transaction_id == new_split_txn.id)
        )
    ).scalars().all()
    assert len(split_rows) == 2
    assert sum(s.amount for s in split_rows) == Decimal("1000.00")

    new_att = (
        await db_session.execute(
            select(TransactionAttachment).where(TransactionAttachment.person_id == dst.id)
        )
    ).scalar_one()
    new_att_path = settings.documents_dir
    assert str(dst.id) in new_att.storage_path
    assert new_att.filename == "receipt.pdf"
    assert new_att.file_size == len(b"%PDF-1.4 receipt bytes")
    assert Path(new_att.storage_path).read_bytes() == b"%PDF-1.4 receipt bytes"
    assert new_att_path  # documents_dir was used

    new_rec = (
        await db_session.execute(
            select(RecurringSeries).where(RecurringSeries.person_id == dst.id)
        )
    ).scalar_one()
    assert new_rec.merchant_key == "netflix"
    assert new_rec.llm_verdict == "recurring"
    assert new_rec.median_gap_days == 30

    # Idempotent re-import: zero new imports, everything skipped.
    res2 = await import_zip(db_session, dst.id, file=await _upload(backup))
    assert res2.transactions_imported == 0
    assert res2.counterparties_imported == 0
    assert res2.tags_imported == 0
    assert res2.splits_imported == 0
    assert res2.attachments_imported == 0
    assert res2.transaction_tags_imported == 0
    assert res2.recurring_imported == 0
    assert res2.transactions_skipped >= 2
    assert res2.splits_skipped >= 2
    assert res2.attachments_skipped >= 1


@pytest.mark.asyncio
async def test_v1_backup_without_new_columns_imports(db_session):
    person = Person(id=uuid.uuid4(), name="V1")
    db_session.add(person)
    await db_session.commit()

    holding_old_id = str(uuid.uuid4())
    txn_old_id = str(uuid.uuid4())
    accounts_csv = (
        "id,holding_type,nickname,institution,currency,is_asset,is_active,current_balance,balance_as_of,metadata_json\n"
        f"{holding_old_id},savings_account,Old Savings,HDFC,INR,true,true,1000,2026-04-01,{{}}\n"
    )
    txns_csv = (
        "id,account_id,txn_date,amount,fx_currency,fx_amount,fx_inr_amount,txn_type,"
        "description_raw,merchant_clean,txn_ref,category,user_category,notes,source,"
        "confidence,is_pending,source_row_hash\n"
        f"{txn_old_id},{holding_old_id},2026-04-05,-100,,, ,standard,Old coffee,,,Food & Dining,,,statement,confirmed,false,\n"
    )
    recurring_csv = (
        "id,merchant_label,kind,cadence,status,typical_amount,suggested_category,next_expected\n"
        f"{uuid.uuid4()},Old Gym,UPI,monthly,active,1000,,2026-05-01\n"
    )
    backup = _zip_bytes({
        "manifest.json": json.dumps({"schema_version": 1, "counts": {}}),
        "accounts.csv": accounts_csv,
        "transactions.csv": txns_csv,
        "recurring.csv": recurring_csv,
    })

    res = await import_zip(db_session, person.id, file=await _upload(backup))
    assert res.accounts_imported == 1
    assert res.transactions_imported == 1
    # v1 recurring rows lack merchant_key -> skipped safely.
    assert res.recurring_imported == 0
    assert res.recurring_skipped == 1
    txn = (
        await db_session.execute(select(Transaction).where(Transaction.person_id == person.id))
    ).scalar_one()
    assert txn.description_raw == "Old coffee"
    assert txn.nature is None
    assert txn.needs_review is False


@pytest.mark.asyncio
async def test_malicious_or_missing_attachment_blob_skipped(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "documents_dir", str(tmp_path))
    person = Person(id=uuid.uuid4(), name="Mal")
    db_session.add(person)
    await db_session.commit()

    att_id = str(uuid.uuid4())
    backup = _zip_bytes({
        "manifest.json": json.dumps({"schema_version": 2}),
        "transaction_attachments.csv": (
            "id,transaction_id,filename,content_type,file_size,blob_path\n"
            f"{att_id},missing-txn,evil.pdf,application/pdf,10,../../etc/passwd\n"
        ),
    })
    res = await import_zip(db_session, person.id, file=await _upload(backup))
    assert res.attachments_imported == 0
    assert res.attachments_skipped == 1
    rows = (
        await db_session.execute(
            select(TransactionAttachment).where(TransactionAttachment.person_id == person.id)
        )
    ).scalars().all()
    assert rows == []
