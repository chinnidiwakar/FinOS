"""
Regression guard: GET /transactions/export must apply the same filters as the
ledger view (GET /transactions).

Found during the 2026-07-08 deep audit — the export endpoint didn't exclude
the cc_payment "received" acknowledgment leg (_HIDE_CC_PAYMENT_ACK), so an
exported CSV showed money arriving twice for every card payment even though
the on-screen ledger correctly hides the ack row.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from api.models.holdings import Holding
from api.models.persons import Person
from api.models.transactions import Transaction, TxnType
from api.routes.v1.transactions import export_csv


async def _make_account(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    holding = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="credit_card",
        nickname="Test Card", institution="HDFC", currency="INR",
        is_asset=False, metadata_={"last4": "1234"},
    )
    db_session.add(holding)
    await db_session.commit()
    return person, holding


@pytest.mark.asyncio
async def test_export_excludes_cc_payment_ack(db_session, monkeypatch):
    person, holding = await _make_account(db_session)
    db_session.add_all([
        Transaction(
            id=uuid.uuid4(), account_id=holding.id, person_id=person.id,
            txn_date=date(2026, 4, 5), amount=Decimal("-500.00"),
            description_raw="Grocery spend", txn_type=TxnType.standard,
            source="statement", source_row_hash=str(uuid.uuid4()),
        ),
        # The card-side "payment received" ack leg — real money movement is
        # the debit on the paying account, already visible elsewhere. Ledger
        # hides this; export must too.
        Transaction(
            id=uuid.uuid4(), account_id=holding.id, person_id=person.id,
            txn_date=date(2026, 4, 6), amount=Decimal("500.00"),
            description_raw="Payment received", txn_type=TxnType.cc_payment,
            source="statement", source_row_hash=str(uuid.uuid4()),
        ),
    ])
    await db_session.commit()

    monkeypatch.setattr(
        "api.routes.v1.transactions.AsyncSessionLocal",
        async_sessionmaker(db_session.bind, expire_on_commit=False),
    )
    resp = await export_csv(
        db_session, person.id,
        account_id=None, from_date=None, to_date=None, search=None, needs_review=False,
    )
    chunks = [chunk async for chunk in resp.body_iterator]
    body = "".join(chunks)

    assert "Grocery spend" in body
    assert "Payment received" not in body


@pytest.mark.asyncio
async def test_export_neutralises_csv_formula_injection(db_session, monkeypatch):
    """A description beginning with = + - @ (or tab/CR) must not become a live
    spreadsheet formula when the CSV is opened in Excel/Sheets."""
    person, holding = await _make_account(db_session)
    db_session.add(Transaction(
        id=uuid.uuid4(), account_id=holding.id, person_id=person.id,
        txn_date=date(2026, 4, 5), amount=Decimal("-500.00"),
        description_raw='=HYPERLINK("http://evil.example","click")',
        txn_type=TxnType.standard, source="statement", source_row_hash=str(uuid.uuid4()),
    ))
    await db_session.commit()

    monkeypatch.setattr(
        "api.routes.v1.transactions.AsyncSessionLocal",
        async_sessionmaker(db_session.bind, expire_on_commit=False),
    )
    resp = await export_csv(
        db_session, person.id,
        account_id=None, from_date=None, to_date=None, search=None, needs_review=False,
    )
    body = "".join([chunk async for chunk in resp.body_iterator])

    # Neutralised with a leading apostrophe; the raw "=HYPERLINK" cell must not appear.
    assert "'=HYPERLINK" in body
    assert ',=HYPERLINK' not in body

