"""AI PDF extraction fallback: JSON parsing, opt-in ingest flags and LLM skip."""

import uuid
from pathlib import Path
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from api.models.holdings import Holding
from api.models.persons import Person
from api.models.transactions import Transaction
from api.services import statement_ai
from api.services.categorization import LLMSkipped
from api.services.statement_ai import (
    extract_statement_with_ai,
    ingest_statement_with_ai,
    parse_ai_statement_json,
)


AI_JSON = """```json
{
  "last4": "6520",
  "statement_period": "Dec 2026",
  "statement_date": "2026-12-28",
  "due_date": "2027-01-17",
  "total_due": "12,500.00",
  "min_due": "500",
  "opening_balance": "2,000",
  "closing_balance": "14,000",
  "transactions": [
    {"date": "2026-12-05", "description": "AI SHOP PURCHASE", "amount": -2500, "balance": 9500},
    {"date": "2026-12-20", "description": "PAYMENT RECEIVED", "amount": "5,000.50", "balance": 14000},
    {"date": "not-a-date", "description": "skip me", "amount": -1}
  ]
}
```"""


def test_parse_ai_statement_json_fenced():
    extraction = parse_ai_statement_json(AI_JSON)
    s = extraction.summary
    assert s.last4 == "6520"
    assert s.statement_period == "Dec 2026"
    assert s.statement_date == date(2026, 12, 28)
    assert s.due_date == date(2027, 1, 17)
    assert s.total_due == Decimal("12500.00")
    assert s.min_due == Decimal("500")
    assert s.closing_balance == Decimal("14000")
    assert len(extraction.transactions) == 2
    assert extraction.transactions[0].amount == Decimal("-2500")
    assert extraction.transactions[0].txn_date == date(2026, 12, 5)
    assert extraction.transactions[1].amount == Decimal("5000.50")


def test_parse_ai_statement_json_rejects_bad_shapes():
    with pytest.raises(ValueError):
        parse_ai_statement_json("not json at all")
    with pytest.raises(ValueError):
        parse_ai_statement_json('{"transactions": []}')
    with pytest.raises(ValueError):
        parse_ai_statement_json('{"transactions": "nope"}')


async def test_extract_statement_with_ai_formats_prompt(monkeypatch):
    seen = {}

    async def fake_complete(prompt, max_tokens):
        seen["prompt"] = prompt
        seen["max_tokens"] = max_tokens
        return AI_JSON

    monkeypatch.setattr(statement_ai, "complete_text", fake_complete)
    result = await extract_statement_with_ai("STATEMENT RAW TEXT 123")
    assert "STATEMENT RAW TEXT 123" in seen["prompt"]
    assert len(result.transactions) == 2


async def test_extract_statement_with_ai_propagates_llm_skipped(monkeypatch):
    async def skip(prompt, max_tokens):
        raise LLMSkipped("No LLM API key configured")

    monkeypatch.setattr(statement_ai, "complete_text", skip)
    with pytest.raises(LLMSkipped):
        await extract_statement_with_ai("text")


async def _person_holding(db_session):
    person = Person(id=uuid.uuid4(), name="AI Tester")
    db_session.add(person)
    holding = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="credit_card",
        nickname="Regalia Gold", institution="HDFC Bank", currency="INR",
        is_asset=False, metadata_={"last4": "6520"},
    )
    db_session.add(holding)
    await db_session.commit()
    return person, holding


async def test_ingest_statement_with_ai_flags_rows_needs_review(db_session, monkeypatch):
    person, holding = await _person_holding(db_session)

    monkeypatch.setattr(statement_ai, "extract_pdf_text", lambda path, password=None: "STATEMENT TEXT BODY THAT IS LONG ENOUGH TO PARSE")
    monkeypatch.setattr(statement_ai, "complete_text", lambda prompt, max_tokens: _async(AI_JSON))

    inserted, skipped, summary = await ingest_statement_with_ai(
        db_session,
        holding.id,
        person.id,
        "stmt.pdf",
        Path("ignored.pdf"),
        [None],
        source_ref="ai_pdf:test",
    )
    assert inserted == 2
    assert skipped == 0
    assert summary.last4 == "6520"

    rows = (await db_session.execute(select(Transaction))).scalars().all()
    by_desc = {r.description_raw: r for r in rows}
    assert "AI SHOP PURCHASE" in by_desc
    shop = by_desc["AI SHOP PURCHASE"]
    assert shop.amount == Decimal("-2500.00")
    assert shop.needs_review is True
    assert shop.source == "statement"
    assert shop.account_id == holding.id

    # Closing balance snapshot is written from the AI summary.
    from api.models.holdings import HoldingValuation

    valuations = (await db_session.execute(select(HoldingValuation))).scalars().all()
    assert any(v.value == Decimal("14000.00") for v in valuations)


async def _async(value):
    return value
