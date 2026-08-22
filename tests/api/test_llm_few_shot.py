"""
Regression coverage for the LLM few-shot learning + prompt clarification
added 2026-07-11.

- _correction_exemplars mines this person's own corrections into (merchant,
  category) pairs, so the LLM stops guessing generically on merchants it has
  no way to know (a personal name that's actually a family member or vendor).
  Only consensus merchants are used — a single one-off correction is a weak
  signal for a prompt example (Step 2's rule learning already surfaces those
  as a suggestion instead).
- _build_prompt's new "Credit Card Payment" clarification, added after
  finding the LLM repeatedly tagging ordinary card purchases (an SMS/email
  ALERTING about a purchase made with the card) as if they were bill
  payments to the card issuer.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from api.models.holdings import Holding
from api.models.persons import Person
from api.models.transactions import Transaction, TxnType
from api.schemas.categories import STANDARD_CATEGORIES
from api.services.categorization import _build_prompt, _correction_exemplars, _parse_llm_response


def test_prompt_clarifies_credit_card_payment_vs_card_purchase():
    prompt = _build_prompt("uuid1: some txn", "Arun")
    assert "Credit Card Payment" in prompt
    assert "ALERTS about a purchase MADE USING the card" in prompt


def test_prompt_tells_model_to_always_mark_lending_unsure():
    prompt = _build_prompt("uuid1: some txn", "Arun")
    assert "Always add a ? after \"Lending\"" in prompt


def test_lending_is_always_forced_to_needs_review_even_without_question_mark():
    """A fresh LLM guess of "Lending" must never be silently confident — a
    personal name in a narration can't prove a loan (could be rent, a gift,
    a bill split). Found 2026-07-11: several people got auto-tagged Lending
    from nothing but a name, and it was wrong for most of them."""
    txn = Transaction(
        id=uuid.uuid4(), account_id=uuid.uuid4(), person_id=uuid.uuid4(),
        txn_date=date(2026, 4, 1), amount=Decimal("-1000.00"),
        description_raw="UPI-SOME PERSON", txn_type=TxnType.standard,
        source="statement", source_row_hash=str(uuid.uuid4()),
    )
    txn_map = {str(txn.id): txn}
    # Model answered WITHOUT a "?" — confident on its face.
    _parse_llm_response(f"{txn.id}: Lending", txn_map, STANDARD_CATEGORIES)
    assert txn.category == "Lending"
    assert txn.needs_review is True


def test_other_categories_are_not_force_reviewed():
    txn = Transaction(
        id=uuid.uuid4(), account_id=uuid.uuid4(), person_id=uuid.uuid4(),
        txn_date=date(2026, 4, 1), amount=Decimal("-1000.00"),
        description_raw="SWIGGY ORDER", txn_type=TxnType.standard,
        source="statement", source_row_hash=str(uuid.uuid4()),
    )
    txn_map = {str(txn.id): txn}
    _parse_llm_response(f"{txn.id}: Food & Dining", txn_map, STANDARD_CATEGORIES)
    assert txn.needs_review is False


def test_prompt_renders_exemplar_block_when_provided():
    prompt = _build_prompt(
        "uuid1: some txn", "Arun",
        exemplars=[("Manoj Kumar Yadav", "Groceries")],
    )
    assert '"Manoj Kumar Yadav" → Groceries' in prompt


def test_prompt_has_no_exemplar_block_when_none_given():
    prompt = _build_prompt("uuid1: some txn", "Arun", exemplars=None)
    assert "previously corrected these merchants" not in prompt


@pytest.mark.asyncio
async def test_correction_exemplars_only_includes_consensus_merchants(db_session):
    p = Person(id=uuid.uuid4(), name="Arun")
    db_session.add(p)
    holding = Holding(
        id=uuid.uuid4(), person_id=p.id, holding_type="savings_account",
        nickname="Test Savings", institution="Axis", currency="INR",
        is_asset=True, metadata_={"account_number": "123"},
    )
    db_session.add(holding)

    def txn(merchant, desc, category, day):
        return Transaction(
            id=uuid.uuid4(), account_id=holding.id, person_id=p.id,
            txn_date=date(2026, 4, day), amount=Decimal("-100.00"),
            description_raw=desc, merchant_clean=merchant,
            txn_type=TxnType.standard, source="statement",
            source_row_hash=str(uuid.uuid4()), user_category=category,
        )

    db_session.add_all([
        # Consensus: both corrections agree -> should appear
        txn("Manoj Kumar Yadav", "UPI-MANOJ KUMAR YADAV", "Groceries", 1),
        txn("Manoj Kumar Yadav", "UPI-MANOJ KUMAR YADAV", "Groceries", 2),
        # Disagreement: should NOT appear as an exemplar
        txn("Gaurav", "UPI-GAURAV", "Lending", 3),
        txn("Gaurav", "UPI-GAURAV", "Other", 4),
    ])
    await db_session.commit()

    exemplars = await _correction_exemplars(db_session, p.id)
    merchants = [m for m, _ in exemplars]
    assert "Manoj Kumar Yadav" in merchants
    assert "Gaurav" not in merchants
    assert dict(exemplars)["Manoj Kumar Yadav"] == "Groceries"
