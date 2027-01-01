"""Synthetic CSVs, a stub completion provider, and a private in-memory ledger."""

import hashlib
import json
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from api.core.deps import get_person_id
from api.models.transactions import CategoryRule, Transaction, TxnType
from api.routes.v1.imports import router
from api.services import categorization, csv_import

CSV = "Date,Description,Amount\n2026-01-03,Private purchase,-762.1354\n"
MAPPING = {"date": "Date", "description": "Description", "amount": "Amount"}
ROW = {"txn_date": "2026-01-03", "amount": "-9.00", "description": "Meal"}


@pytest.fixture
async def api():
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_person_id] = lambda: uuid4()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


async def test_ai_requires_opt_in_and_only_sees_labels_and_types(api, monkeypatch):
    mapping = {"date": "When", "description": "What", "amount": "Delta"}
    completion = AsyncMock(return_value=json.dumps({
        "suggested_mapping": mapping, "amount_mode": "signed", "date_format": "YYYY-MM-DD",
    }))
    monkeypatch.setattr(categorization, "complete_text", completion)
    files = {"file": ("private-name.csv", CSV.replace("Date,Description,Amount", "When,What,Delta"))}
    local = await api.post("/preview", files=files)
    completion.assert_not_awaited()
    assert local.json()["ai_used"] is False
    result = (await api.post("/preview?use_ai=true", files=files)).json()
    assert result["ai_used"] and result["suggested_mapping"]["amount"] == "Delta"
    assert result["sample_rows"][0]["What"] == "Private purchase"
    prompt = str(completion.await_args)
    assert "Delta" in prompt and "number" in prompt
    for private in ("Private purchase", "762", "2026-01-03", "private-name"):
        assert private not in prompt


@pytest.mark.parametrize("answer", [
    RuntimeError("private provider details"), "not JSON", "[]",
    json.dumps({"suggested_mapping": {**MAPPING, "amount": "Balance"},
                "date_format": "YYYY-MM-DD", "amount_mode": "signed"}),
    json.dumps({"suggested_mapping": {**MAPPING, "description": "Date"},
                "date_format": "YYYY-MM-DD", "amount_mode": "signed"}),
    json.dumps({"suggested_mapping": MAPPING, "date_format": "guess", "amount_mode": "signed"}),
])
async def test_ai_failure_retains_local_preview(api, monkeypatch, answer):
    completion = AsyncMock(side_effect=answer) if isinstance(answer, Exception) else AsyncMock(return_value=answer)
    monkeypatch.setattr(categorization, "complete_text", completion)
    result = (await api.post("/preview?use_ai=true", files={"file": ("demo.csv", CSV)})).json()
    assert not result["ai_used"] and result["ai_message"]
    assert result["suggested_mapping"]["amount"] == "Amount"
    assert "private provider details" not in result["ai_message"]


async def test_headerless_csv_never_sends_first_transaction(api, monkeypatch):
    provider = AsyncMock()
    monkeypatch.setattr(categorization, "complete_text", provider)
    result = await api.post("/preview?use_ai=true", files={"file": ("demo.csv", CSV.splitlines()[1])})
    provider.assert_not_awaited()
    assert result.status_code == 422 or result.json()["ai_used"] is False


@pytest.mark.parametrize("content", [b"\xff\xfe", b"Date,Date,Amount\n", b"Date,,Amount\n", b"\n"])
async def test_invalid_file_is_actionable(api, content):
    response = await api.post("/preview", files={"file": ("demo.csv", content)})
    assert response.status_code == 422 and response.json()["detail"]


@pytest.mark.parametrize("change", [
    {"mapping": {**MAPPING, "date": "Missing"}},
    {"mapping": {**MAPPING, "notes": "Missing"}},
    {"mapping": {**MAPPING, "description": "Date"}},
    {"mapping": {**MAPPING, "unknown": "Date"}},
    {"amount_mode": "typo"}, {"date_format": "guess"},
])
async def test_invalid_mapping_fails_before_parsing_rows(api, change):
    response = await api.post("/parse", json={"csv_text": CSV, "mapping": MAPPING, **change})
    assert response.status_code == 422


def test_description_is_not_treated_as_a_credit_column():
    preview = csv_import.preview_csv("Date,Description,Amount,Merchant\n2027-01-01,Coffee,-40.50,Blue Tokai\n")
    assert preview["suggested_mapping"]["description"] == "Description"
    assert preview["suggested_mapping"]["credit"] is None
    assert preview["suggested_mapping"]["amount"] == "Amount"
    assert preview["amount_mode"] == "signed"


def test_split_amounts_and_editable_errors_with_source_lines():
    content = (
        "\ufeffValue Date,Narration,Debit Amount,Credit Amount\n"
        "01/02/2026,Deposit,0.00,4.1234\n"
        "01/15/2026,Meal,12,0\n"
        "01/16/2026,Ambiguous,1,3\n"
        "01/17/2026,Absent,0,0\n"
        "invalid,Correct me,12,\n"
    )
    preview = csv_import.preview_csv(content)
    assert preview["amount_mode"] == "debit_credit"
    assert preview["date_format"] == "MM/DD/YYYY"
    result = csv_import.parse_import(
        content, preview["suggested_mapping"], preview["date_format"], preview["amount_mode"]
    )
    assert [(r["line"], r["amount"]) for r in result["rows"]] == [(2, "4.1234"), (3, "-12")]
    assert [e["line"] for e in result["errors"]] == [4, 5, 6]
    assert result["errors"][-1]["raw"]["Narration"] == "Correct me"


def test_preview_samples_and_malformed_rows_stay_string_valued():
    content = CSV + "2026-01-03,Short\n2026-01-04,Extra,5,extra\n" + "2026-01-05,Lunch,4\n" * 9
    preview = csv_import.preview_csv(content)
    assert preview["row_count"] == 12 and len(preview["sample_rows"]) == 8
    parsed = csv_import.parse_import(content, MAPPING)
    assert [e["line"] for e in parsed["errors"]] == [3, 4]
    for row in preview["sample_rows"] + [e["raw"] for e in parsed["errors"]]:
        assert all(isinstance(k, str) and isinstance(v, str) for k, v in row.items())


@pytest.mark.parametrize("amount", [
    "NaN", "Infinity", "0", "-0.00", "1.23456", "100000000000000", "1e9999", "3,4", "1_000",
])
async def test_invalid_amounts_cannot_be_parsed_or_committed(amount):
    parsed = csv_import.parse_import(CSV.replace("-762.1354", f'"{amount}"'), MAPPING)
    assert not parsed["rows"] and parsed["errors"][0]["line"] == 2
    session = AsyncMock(spec=AsyncSession)
    with pytest.raises(ValueError):
        await csv_import.commit_import(session, uuid4(), uuid4(), [ROW, {**ROW, "amount": amount}])
    session.execute.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.fixture
def ledger():
    # Use SQLite's compatible INSERT ... ON CONFLICT ... RETURNING with no shared fixtures.
    engine = create_engine("sqlite://")
    Transaction.__table__.create(engine)
    CategoryRule.__table__.create(engine)
    with Session(engine) as db:
        session = AsyncMock(spec=AsyncSession, wraps=db)
        yield db, session
    engine.dispose()


async def test_retry_dedupe_and_rules_only_touch_new_transactions(ledger, monkeypatch):
    db, session = ledger
    person, account = uuid4(), uuid4()
    rule = CategoryRule(pattern="meal", pattern_type="contains", category="Food")
    db.add(rule)
    db.commit()

    async def defaults(db_session, person_id, transactions):
        assert db_session is session and person_id == person
        assert len(transactions) == 2
        for transaction in transactions:
            transaction.category = "Other"

    match = AsyncMock(side_effect=defaults)
    monkeypatch.setattr(csv_import, "match_new_transactions", match, raising=False)
    rows = [ROW, {**ROW, "amount": "-9"}, {**ROW, "amount": "-9.1234", "category": "Transfer"}]
    result = await csv_import.commit_import(session, person, account, rows)
    assert result == {"inserted": 2, "skipped": 1}
    session.commit.assert_awaited_once()
    assert session.execute.await_count <= 4
    assert rule.hit_count == 2
    first, second = db.scalars(select(Transaction).order_by(Transaction.amount.desc()))
    assert first.category == "Food" and not first.needs_review
    assert second.amount == Decimal("-9.1234") and second.user_category == "Transfer"
    assert second.txn_type == TxnType.transfer
    first.notes = "keep this edit"
    db.commit()
    retry = await csv_import.commit_import(session, person, account, [{**ROW, "amount": "-9.0000"}])
    assert retry == {"inserted": 0, "skipped": 1}
    assert first.notes == "keep this edit" and rule.hit_count == 2
    match.assert_awaited_once()


async def test_preexisting_scale_specific_csv_hash_is_respected(ledger, monkeypatch):
    db, session = ledger
    person, account = uuid4(), uuid4()
    monkeypatch.setattr(csv_import, "match_new_transactions", AsyncMock(), raising=False)
    await csv_import.commit_import(session, person, account, [ROW])
    txn = db.scalar(select(Transaction))
    txn.source_row_hash = hashlib.sha256(f"csv|{account}|2026-01-03|-9.0|Meal".encode()).hexdigest()
    db.commit()
    retry = await csv_import.commit_import(session, person, account, [{**ROW, "amount": "-9.000"}])
    assert retry == {"inserted": 0, "skipped": 1}


async def test_matching_failure_rolls_back_import(ledger, monkeypatch):
    db, session = ledger
    failed = AsyncMock(side_effect=RuntimeError("matching failed"))
    monkeypatch.setattr(csv_import, "match_new_transactions", failed, raising=False)
    with pytest.raises(RuntimeError, match="matching failed"):
        await csv_import.commit_import(session, uuid4(), uuid4(), [ROW])
    assert db.scalar(select(Transaction)) is None
    session.commit.assert_not_awaited()
