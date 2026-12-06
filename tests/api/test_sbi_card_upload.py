"""
End-to-end: a password-protected SBI Card PDF uploaded with NO typed password
must be unlocked from the vault DOB + the card's metadata last-4.

The encrypted fixture is generated at test time from a synthetic statement — no
real statement and no real password ever enters the repo.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio

from api.models.holdings import Holding
from api.models.persons import Person
from api.repos.statement_secrets import set_dob

pypdf = pytest.importorskip("pypdf")

# Minimal SBI Card page-1 layout (see parsers/sbi_card_pdf.py).
_STATEMENT_TEXT = """\
GSTIN of SBI Card : 06AAECS5981K1ZV
TEST USER Credit Card Number
XXXX XXXX XXXX XX83
*Total Amount Due ( ` )
1,108.00
**Minimum Amount Due( ` )
STMT No. : A26120399034
CKYC No. : 20057350475719 200.00
Credit Limit( ` ) (including cash) Cash Limit( ` )(as part of credit limit) Statement Date
3,13,000.00 93,900.00 04 Dec 2026
Available Credit Limit ( ` ) Available Cash Limit ( ` ) Payment Due Date
3,11,892.45 93,900.00 24 Dec 2026
Date Transaction Details Amount ( ` )
for Statement Period: 05 Nov 26 to 04 Dec 26
13 Nov 26 Swiggy Instamart BENGALURU IN 903.00 D
26 Nov 26 SWIGGY INSTAMART PR Bangalore IN 260.00 D
Transactions highlighted in grey color, if any, do not form part of Purchases & Other Debits.
"""


def _make_encrypted_pdf(path, password: str) -> None:
    """Build a one-page PDF whose text is _STATEMENT_TEXT, encrypted with password.

    Written by hand (no reportlab dependency) using a tiny Type1 font + text
    stream, then encrypted with pypdf.
    """
    lines = _STATEMENT_TEXT.splitlines()
    ops = ["BT", "/F1 9 Tf", "12 TL", "40 800 Td"]
    for line in lines:
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        ops.append(f"({escaped}) Tj T*")
    ops.append("ET")
    stream = "\n".join(ops).encode("latin-1")

    from pypdf.generic import DictionaryObject, NameObject, StreamObject

    writer = pypdf.PdfWriter()
    page = writer.add_blank_page(width=595, height=842)
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({
            NameObject("/F1"): DictionaryObject({
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            })
        })
    })
    content = StreamObject()
    content._data = stream  # noqa: SLF001 — pypdf internal write path
    page[NameObject("/Contents")] = writer._add_object(content)  # noqa: SLF001

    writer.encrypt(password)
    with open(path, "wb") as fh:
        writer.write(fh)


@pytest_asyncio.fixture
async def person_with_card(db_session):
    person = Person(id=uuid.uuid4(), name="Test User")
    db_session.add(person)
    card = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="credit_card",
        nickname="SBI Card PULSE", institution="SBI Card", currency="INR",
        is_asset=False, metadata_={"last4": "5172"},
    )
    db_session.add(card)
    await db_session.commit()
    await set_dob(db_session, person.id, date(1990, 3, 15))
    await db_session.commit()
    return person, card


@pytest.mark.asyncio
async def test_derived_password_opens_protected_pdf(db_session, person_with_card, tmp_path):
    person, card = person_with_card
    # Expected scheme: DDMMYYYY + last4 → 15031990 + 5172
    pdf = tmp_path / "statement.pdf"
    _make_encrypted_pdf(pdf, "150319905172")

    from api.routes.v1.statements import _password_candidates
    from api.services.parser_registry import find_parser

    assert pypdf.PdfReader(str(pdf)).is_encrypted

    candidates = await _password_candidates(db_session, person.id, card, None)
    assert "150319905172" in candidates

    parser = None
    for pw in candidates:
        parser = find_parser(pdf, password=pw, holding_type="credit_card")
        if parser is not None:
            break
    assert parser is not None, "derived password should have unlocked the PDF"

    txns = parser.parse(pdf)
    assert len(txns) == 2
    assert txns[0].amount == Decimal("-903.00")
    assert parser.statement_summary(pdf).total_due == Decimal("1108.00")


@pytest.mark.asyncio
async def test_no_dob_means_no_derived_candidates(db_session, person_with_card):
    person, card = person_with_card
    from api.models.statement_secrets import StatementSecrets
    from api.routes.v1.statements import _password_candidates

    # Wipe the DOB we set in the fixture.
    row = await db_session.get(StatementSecrets, person.id)
    if row is not None:
        row.dob_enc = None
        await db_session.commit()

    candidates = await _password_candidates(db_session, person.id, card, None)
    # Without a DOB, only the bare last-4 fallback remains (still worth trying).
    assert "5172" in candidates
    assert not any(len(c) == 12 and c.isdigit() for c in candidates if c)
