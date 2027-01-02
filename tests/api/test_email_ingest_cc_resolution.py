"""
Statement email account resolution: some banks don't reveal a full last4 in
the statement subject — Axis masks to 2 digits ("ending XX84"), HDFC's
subject has no digits at all, and relationship/combined statements often
reveal no account identifier at all. _extract_last2_suffix /
_resolve_account_by_bank are the fallback that match against this person's
own holdings (CC or savings) instead of giving up.
"""

import uuid

import pytest
import pytest_asyncio

from api.models.holdings import Holding
from api.models.persons import Person
from api.services.email_ingest import (
    _bank_from_sender,
    _extract_last2_suffix,
    _extract_last4,
    _process_statement_attachment,
    _resolve_account_by_bank,
)

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def person_with_axis_cards(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    cards = [
        Holding(
            id=uuid.uuid4(), person_id=person.id, holding_type="credit_card",
            nickname="Axis My Zone", institution="Axis Bank", currency="INR",
            is_asset=False, metadata_={"last4": "5110"},
        ),
        Holding(
            id=uuid.uuid4(), person_id=person.id, holding_type="credit_card",
            nickname="Axis Neo", institution="Axis Bank", currency="INR",
            is_asset=False, metadata_={"last4": "5184"},
        ),
        Holding(
            id=uuid.uuid4(), person_id=person.id, holding_type="credit_card",
            nickname="HDFC Tata Infinity", institution="HDFC Bank", currency="INR",
            is_asset=False, metadata_={"last4": "3410"},
        ),
        Holding(
            id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
            nickname="Axis Salary", institution="Axis Bank", currency="INR",
            is_asset=True, metadata_={"last4": "0129"},
        ),
    ]
    for c in cards:
        db_session.add(c)
    await db_session.commit()
    return person, cards


def test_extract_last4_unaffected_by_full_reveal():
    assert _extract_last4("Your card ending 3410") == "3410"


def test_extract_last4_returns_none_for_2digit_mask():
    assert _extract_last4("Statement ending XX84 - May 2026") is None


def test_extract_last2_suffix_from_axis_subject():
    assert _extract_last2_suffix("Your Axis Bank Neo Credit Card Statement ending XX84 - May 2026") == "84"


def test_extract_last2_suffix_returns_none_when_absent():
    assert _extract_last2_suffix("Your HDFC Bank - Tata Neu Infinity Credit Card Statement - June-2026") is None


def test_extract_last4_single_x_mask():
    # Kotak's subject masks with one "X", not a run of XX/XXXX:
    # "Your Account Statement for Kotak A/c X3703"
    assert _extract_last4("Your Account Statement for Kotak A/c X3703") == "3703"


def test_extract_last4_run_of_x_still_works():
    assert _extract_last4("Statement ending XXXX5008") == "5008"


def test_bank_from_sender_kotak_bank_in():
    assert _bank_from_sender("BankStatements@kotak.bank.in") == "kotak"


def test_bank_from_sender_kotak_com():
    assert _bank_from_sender("noreply@kotak.com") == "kotak"


def test_bank_from_sender_unknown():
    assert _bank_from_sender("someone@example.com") == "unknown"


async def test_resolve_account_by_bank_matches_unique_suffix(db_session, person_with_axis_cards):
    person, cards = person_with_axis_cards
    neo = cards[1]
    account_id = await _resolve_account_by_bank(db_session, person.id, "axis", suffix="84", holding_type="credit_card")
    assert account_id == neo.id


async def test_resolve_account_by_bank_ambiguous_without_suffix_returns_none(db_session, person_with_axis_cards):
    person, _ = person_with_axis_cards
    # Two Axis cards on file, no suffix to narrow by -> can't pick one.
    account_id = await _resolve_account_by_bank(db_session, person.id, "axis", suffix=None, holding_type="credit_card")
    assert account_id is None


async def test_resolve_account_by_bank_single_holding_no_suffix_needed(db_session, person_with_axis_cards):
    person, cards = person_with_axis_cards
    hdfc = cards[2]
    # Only one HDFC card on file -> resolves even with no digits at all in the subject.
    account_id = await _resolve_account_by_bank(db_session, person.id, "hdfc", suffix=None, holding_type="credit_card")
    assert account_id == hdfc.id


async def test_resolve_account_by_bank_unknown_bank_returns_none(db_session, person_with_axis_cards):
    person, _ = person_with_axis_cards
    account_id = await _resolve_account_by_bank(db_session, person.id, "unknown", suffix=None, holding_type="credit_card")
    assert account_id is None


async def test_resolve_account_by_bank_suffix_with_no_match_returns_none(db_session, person_with_axis_cards):
    person, _ = person_with_axis_cards
    account_id = await _resolve_account_by_bank(db_session, person.id, "axis", suffix="99", holding_type="credit_card")
    assert account_id is None


async def test_resolve_account_by_bank_matches_savings_when_type_requested(db_session, person_with_axis_cards):
    person, cards = person_with_axis_cards
    savings = cards[3]
    # Same bank as the two ambiguous Axis CCs, but asking for savings_account
    # should resolve to the one savings holding without being confused by them.
    account_id = await _resolve_account_by_bank(db_session, person.id, "axis", suffix=None, holding_type="savings_account")
    assert account_id == savings.id


async def test_resolve_account_by_bank_credit_card_request_ignores_savings(db_session, person_with_axis_cards):
    person, _ = person_with_axis_cards
    # Two Axis CCs exist (ambiguous) — the lone Axis savings holding must
    # never leak into a credit_card-scoped lookup.
    account_id = await _resolve_account_by_bank(db_session, person.id, "axis", suffix=None, holding_type="credit_card")
    assert account_id is None


def test_bank_from_sender_hdfc_net_combined_statement():
    assert _bank_from_sender("HDFC Bank Smart Statement <hdfcbanksmartstatement@hdfcbank.net>") == "hdfc"


def test_bank_from_sender_scapia_federal():
    assert _bank_from_sender("Scapia Federal Credit Card <scapiacards@federalbank.co.in>") == "federal"


@pytest_asyncio.fixture
async def person_with_hdfc_cc_and_savings(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    cc = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="credit_card",
        nickname="HDFC Tata Infinity", institution="HDFC Bank", currency="INR",
        is_asset=False, metadata_={"last4": "3410"},
    )
    savings = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="HDFC Acct", institution="HDFC Bank", currency="INR",
        is_asset=True, metadata_={"last4": "2087"},
    )
    db_session.add(cc)
    db_session.add(savings)
    await db_session.commit()
    return person, cc, savings


async def test_no_last4_statement_falls_through_to_correct_account(
    db_session, person_with_hdfc_cc_and_savings, monkeypatch,
):
    """
    A relationship/combined statement with no last4 in the subject resolves
    ambiguously between this person's one HDFC CC and one HDFC savings
    holding (CC is tried first). If the CC's password candidates don't
    actually decrypt the PDF — because the real attachment is the savings
    relationship statement — the old code gave up with "error" instead of
    falling through to try the savings holding too.
    """
    person, cc, savings = person_with_hdfc_cc_and_savings

    async def fake_ingest(db, *, holding_id, person_id, filename, content, candidate_passwords, source, source_ref, return_password=False):
        if holding_id == cc.id:
            raise ValueError(f"No parser matched '{filename}' with {len(candidate_passwords)} candidate password(s)")
        assert holding_id == savings.id
        return (4, 0, "derived-pw") if return_password else (4, 0)

    monkeypatch.setattr("api.services.statement_ingest.ingest_statement_bytes", fake_ingest)

    status, inserted, last4, _err = await _process_statement_attachment(
        db_session,
        msg_id="msg1",
        sender="HDFC Bank Smart Statement <hdfcbanksmartstatement@hdfcbank.bank.in>",
        subject="HDFC Bank Combined Email Statement for May-2026",
        filename="Arun_Sharma_combined.pdf",
        content=b"fake-pdf-bytes",
        person_id=person.id,
    )

    assert status == "inserted"
    assert inserted == 4
    assert last4 is None


async def test_no_last4_statement_returns_error_when_all_candidates_fail(
    db_session, person_with_hdfc_cc_and_savings, monkeypatch,
):
    person, cc, savings = person_with_hdfc_cc_and_savings

    async def fake_ingest(db, *, holding_id, person_id, filename, content, candidate_passwords, source, source_ref, return_password=False):
        raise ValueError(f"No parser matched '{filename}' with {len(candidate_passwords)} candidate password(s)")

    monkeypatch.setattr("api.services.statement_ingest.ingest_statement_bytes", fake_ingest)

    status, inserted, last4, _err = await _process_statement_attachment(
        db_session,
        msg_id="msg2",
        sender="HDFC Bank Smart Statement <hdfcbanksmartstatement@hdfcbank.bank.in>",
        subject="HDFC Bank Combined Email Statement for May-2026",
        filename="Arun_Sharma_combined.pdf",
        content=b"fake-pdf-bytes",
        person_id=person.id,
    )

    assert status == "error"
    assert inserted == 0
