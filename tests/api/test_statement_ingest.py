"""
statement_ingest tests:
  - Two cards from the same bank with statements due on the same date must
    produce two separate bills, not collide into one (prod incident).
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import select

from api.models.bills import Bill
from api.models.holdings import Holding
from api.models.persons import Person
from api.services.statement_ingest import _run_ingest
from parsers.base import BaseParser, ParsedTxn, StatementSummary

pytestmark = pytest.mark.asyncio


class _FakeCCParser(BaseParser):
    bank_name = "Axis Bank"

    def __init__(self, last4: str, due_date: date, total_due: Decimal):
        super().__init__()
        self._last4 = last4
        self._due_date = due_date
        self._total_due = total_due

    @classmethod
    def detect(cls, file, *, password=None):
        return True

    def parse(self, file):
        return [ParsedTxn(txn_date=self._due_date, amount=Decimal("-10.00"), description_raw="x")]

    def statement_summary(self, file):
        return StatementSummary(
            total_due=self._total_due, min_due=Decimal("100"),
            due_date=self._due_date, statement_period="x", last4=self._last4,
        )


@pytest_asyncio.fixture
async def person(db_session):
    p = Person(id=uuid.uuid4(), name="Test")
    db_session.add(p)
    await db_session.commit()
    return p


async def test_two_cards_same_bank_same_due_date_dont_collide(db_session, person, tmp_path):
    """
    Prod incident: AxisCCPDFParser.bank_name is the generic "Axis Bank" for
    every card, and upsert_bill dedups on (person_id, kind, biller, due_date)
    — with no last4 in that key, two different Axis cards whose statements
    both fell due 08-07 collapsed into one Bill row; the second upload
    silently overwrote the first's amount_due and account_id, losing the
    first card's bill entirely.
    """
    card1 = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="credit_card",
        nickname="Axis A", institution="Axis", currency="INR", is_asset=False,
        metadata_={"last4": "1689"},
    )
    card2 = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="credit_card",
        nickname="Axis B", institution="Axis", currency="INR", is_asset=False,
        metadata_={"last4": "5110"},
    )
    db_session.add_all([card1, card2])
    await db_session.commit()

    due = date(2026, 7, 8)
    dummy_path = tmp_path / "stmt.pdf"
    dummy_path.write_bytes(b"x")

    await _run_ingest(db_session, _FakeCCParser("1689", due, Decimal("588.57")), dummy_path, card1.id, person.id)
    await _run_ingest(db_session, _FakeCCParser("5110", due, Decimal("495.00")), dummy_path, card2.id, person.id)

    bills = (await db_session.execute(select(Bill).where(Bill.person_id == person.id))).scalars().all()
    assert len(bills) == 2
    by_account = {b.account_id: b.amount_due for b in bills}
    assert by_account[card1.id] == Decimal("588.57")
    assert by_account[card2.id] == Decimal("495.00")
