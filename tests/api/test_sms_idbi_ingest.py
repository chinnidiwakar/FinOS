"""
IDBI salary SMS — end-to-end through POST /v1/ingest/sms.

Covers migration 0049 and the parser/service path together:
  - default SMS sender allowlist includes `idbibk` (Android only forwards
    senders on GET /v1/ingest/sms/senders)
  - a Net Banking salary credit books as standard income on the savings
    account and updates the account balance from "Bal INR ..."
  - informational IDBI notices (strike / downtime) are skipped, not booked
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import select

from api.models.holdings import Holding, HoldingValuation
from api.models.persons import Person
from api.models.transactions import Transaction, TxnType
from api.repos import persons as persons_repo

pytestmark = pytest.mark.asyncio

IDBI_SALARY_SMS = (
    "IDBI Bank A/c NN26953 credited for INR 84800.00 through Net Banking. "
    "Bal INR 84800.63 (incl. of chq in clg) as of 03 DEC 18:49 hrs."
)
IDBI_STRIKE_SMS = (
    "Dear Customer, Some Employee Unions have called a strike on Dec 3, 2026. "
    "In case of branch closure,our digital banking channels will remain "
    "available.IDBI Bank."
)


@pytest_asyncio.fixture
async def person_with_idbi_savings(db_session):
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    savings = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="IDBI Salary", institution="IDBI Bank", currency="INR",
        is_asset=True, metadata_={"account_number": "NN26953"},
    )
    db_session.add(savings)
    await db_session.commit()
    token = await persons_repo.ensure_sms_token(db_session, person.id)
    return person, savings, token


async def test_idbi_salary_sms_books_income_and_updates_balance(
    client, db_session, person_with_idbi_savings,
):
    person, savings, token = person_with_idbi_savings

    resp = await client.post(
        "/v1/ingest/sms",
        headers={"X-API-Key": token},
        json={
            "body": IDBI_SALARY_SMS,
            "sender": "VM-IDBIBK-S",
            "received_at": "2026-12-03T18:49:00",
        },
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "inserted"

    txns = (await db_session.execute(
        select(Transaction).where(Transaction.person_id == person.id)
    )).scalars().all()
    assert len(txns) == 1
    txn = txns[0]
    assert txn.amount == Decimal("84800.00")       # positive → income in spend/income
    assert txn.txn_type == TxnType.standard
    assert txn.source == "sms"
    assert txn.txn_date == date(2026, 12, 3)
    assert txn.account_id == savings.id

    val = (await db_session.execute(
        select(HoldingValuation).where(HoldingValuation.holding_id == savings.id)
    )).scalars().one()
    assert val.value == Decimal("84800.63")
    assert val.as_of_date == date(2026, 12, 3)
    assert val.source == "sms"


async def test_idbi_informational_sms_is_skipped(client, db_session, person_with_idbi_savings):
    person, _, token = person_with_idbi_savings

    resp = await client.post(
        "/v1/ingest/sms",
        headers={"X-API-Key": token},
        json={
            "body": IDBI_STRIKE_SMS,
            "sender": "VM-IDBIBK-S",
            "received_at": "2026-12-02T23:58:00",
        },
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "skipped"

    txns = (await db_session.execute(
        select(Transaction).where(Transaction.person_id == person.id)
    )).scalars().all()
    assert txns == []


async def test_default_sms_senders_include_idbi(client, person_with_idbi_savings):
    _, _, token = person_with_idbi_savings

    resp = await client.get("/v1/ingest/sms/senders", headers={"X-API-Key": token})
    assert resp.status_code == 200
    patterns = {s["pattern"] for s in resp.json()["senders"]}
    assert "idbibk" in patterns
