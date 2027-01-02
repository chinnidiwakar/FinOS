"""
IDBI Bank email statement ingest (password = 8-digit Customer ID).

Root cause fixed: IDBI e-statements can't be unlocked by the generic
name+DOB/last4 derivation — the password is the Customer ID (CIF). These tests
cover the email-attachment path:
  - Customer ID harvested from the email body is passed as a password candidate
  - IDBI filename suffix (`..._126953.PDF`) resolves the right account when the
    person has more than one IDBI savings holding
  - a successful unlock is learned as the holding's password override so later
    statements unlock even when the email omits the Customer ID
  - an unresolved unlock produces an actionable error (not "No parser matched")
"""

import uuid

import pytest
import pytest_asyncio
from cryptography.fernet import Fernet

from api.core import crypto
from api.core.config import settings
from api.models.holdings import Holding
from api.models.persons import Person
from api.repos import statement_secrets
from api.services import email_ingest

pytestmark = pytest.mark.asyncio

_TEST_ENCRYPTION_KEY = Fernet.generate_key().decode()

IDBI_FILENAME = "I_24042026_426_2022652_126953.PDF"
IDBI_EMAIL_TEXT = (
    "Dear Customer, Your account statement for April 2026 is attached. "
    "Customer ID: 82744058. The password to open the attachment is your Customer ID."
)
IDBI_SENDER = "IDBI Bank <emailstatement@idbi.co.in>"


async def _no_vault(db, *args, **kwargs):
    return (None, None)


@pytest_asyncio.fixture(autouse=True)
async def _stub_side_paths(monkeypatch):
    # Statement-vault persistence and the investment-PDF peek are not under test.
    monkeypatch.setattr("api.services.statement_vault.store_statement_document", _no_vault)
    monkeypatch.setattr("parsers.mmtc_pamp_pdf.parse_mmtc_pamp_invoice", lambda *a, **k: None)
    monkeypatch.setattr("parsers.nps_statement_pdf.parse_protean_nps_pdf", lambda *a, **k: None)
    # statement_secrets encrypts overrides with Fernet; CI doesn't set ENCRYPTION_KEY.
    monkeypatch.setattr(settings, "encryption_key", _TEST_ENCRYPTION_KEY)
    crypto._fernet.cache_clear()
    yield
    crypto._fernet.cache_clear()


@pytest_asyncio.fixture
async def idbi_holding(db_session):
    person = Person(id=uuid.uuid4(), name="Test User")
    db_session.add(person)
    holding = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="IDBI Salary", institution="IDBI Bank", currency="INR",
        is_asset=True, metadata_={"account_number": "0426104000126953"},
    )
    db_session.add(holding)
    await db_session.commit()
    return person, holding


async def test_idbi_email_customer_id_unlocks_and_is_learned(
    db_session, idbi_holding, monkeypatch,
):
    person, holding = idbi_holding
    captured: dict = {}

    async def fake_ingest(
        db, *, holding_id, person_id, filename, content, candidate_passwords,
        source, source_ref, return_password=False,
    ):
        captured["holding_id"] = holding_id
        captured["passwords"] = list(candidate_passwords)
        return (2, 1, "82744058") if return_password else (2, 1)

    monkeypatch.setattr("api.services.statement_ingest.ingest_statement_bytes", fake_ingest)

    status, inserted, last4, err = await email_ingest._process_statement_attachment(
        db_session,
        msg_id="m1",
        sender=IDBI_SENDER,
        subject="IDBI Bank Account Statement April 2026",
        filename=IDBI_FILENAME,
        content=b"fake-encrypted-pdf",
        person_id=person.id,
        email_text=IDBI_EMAIL_TEXT,
    )

    assert (status, inserted, last4, err) == ("inserted", 2, "6953", None)
    assert captured["holding_id"] == holding.id
    assert captured["passwords"][0] == "82744058"

    # Learned: the working Customer ID is persisted as the holding's override.
    override = await statement_secrets.get_override(db_session, person.id, holding.id)
    assert override.get("password") == "82744058"


async def test_idbi_holding_customer_id_metadata_used_when_email_omits_it(
    db_session, idbi_holding, monkeypatch,
):
    person, holding = idbi_holding
    holding.metadata_ = {**holding.metadata_, "customer_id": "82744058"}
    await db_session.commit()
    captured: dict = {}

    async def fake_ingest(
        db, *, holding_id, person_id, filename, content, candidate_passwords,
        source, source_ref, return_password=False,
    ):
        captured["passwords"] = list(candidate_passwords)
        return (1, 0, "82744058") if return_password else (1, 0)

    monkeypatch.setattr("api.services.statement_ingest.ingest_statement_bytes", fake_ingest)

    status, inserted, _, err = await email_ingest._process_statement_attachment(
        db_session,
        msg_id="m2",
        sender=IDBI_SENDER,
        subject="IDBI Bank Account Statement",
        filename=IDBI_FILENAME,
        content=b"fake-encrypted-pdf",
        person_id=person.id,
        email_text="Dear Customer, please find your statement attached.",
    )
    assert (status, inserted, err) == ("inserted", 1, None)
    assert "82744058" in captured["passwords"]


async def test_idbi_filename_suffix_disambiguates_multiple_accounts(
    db_session, idbi_holding, monkeypatch,
):
    person, holding = idbi_holding
    other = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="IDBI Secondary", institution="IDBI Bank", currency="INR",
        is_asset=True, metadata_={"account_number": "0426104000999999"},
    )
    db_session.add(other)
    await db_session.commit()
    captured: dict = {}

    async def fake_ingest(
        db, *, holding_id, person_id, filename, content, candidate_passwords,
        source, source_ref, return_password=False,
    ):
        captured["holding_id"] = holding_id
        return (1, 0, "82744058") if return_password else (1, 0)

    monkeypatch.setattr("api.services.statement_ingest.ingest_statement_bytes", fake_ingest)

    status, _, last4, _ = await email_ingest._process_statement_attachment(
        db_session,
        msg_id="m3",
        sender=IDBI_SENDER,
        subject="IDBI Bank Account Statement",
        filename="I_07112026_426_704172_126953.pdf",
        content=b"fake-encrypted-pdf",
        person_id=person.id,
        email_text=IDBI_EMAIL_TEXT,
    )
    assert status == "inserted"
    assert last4 == "6953"
    assert captured["holding_id"] == holding.id  # not `other`


async def test_idbi_unlock_failure_is_actionable(db_session, idbi_holding, monkeypatch):
    person, _ = idbi_holding

    async def fake_ingest(
        db, *, holding_id, person_id, filename, content, candidate_passwords,
        source, source_ref, return_password=False,
    ):
        raise ValueError(
            f"No parser matched '{filename}' with {len(candidate_passwords)} candidate password(s)"
        )

    monkeypatch.setattr("api.services.statement_ingest.ingest_statement_bytes", fake_ingest)

    status, inserted, last4, err = await email_ingest._process_statement_attachment(
        db_session,
        msg_id="m4",
        sender=IDBI_SENDER,
        subject="IDBI Bank Account Statement",
        filename=IDBI_FILENAME,
        content=b"fake-encrypted-pdf",
        person_id=person.id,
        email_text="Dear Customer, please find your statement attached.",
    )
    assert status == "error"
    assert inserted == 0
    assert err and "Customer ID" in err
    assert "No parser matched" not in err
