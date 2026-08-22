"""
Bill notification email ingest tests: Amazon Pay (Bharat Connect/BBPS) utility
bill reminders + payment confirmations, and Airtel's own bill/receipt emails.

Covers the full path: email_ingest.process_message() routing → bills-table
upsert (reminder) → settle_bill_by_account (Amazon Pay's own "paid" signal) /
reconcile_bills (Airtel's account-ref-less receipt, amount+date fallback).
"""

import email.message
import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import select, text

from api.models.bills import Bill
from api.models.holdings import Holding
from api.models.persons import Person
from api.models.transactions import Transaction, TxnType
from api.repos.bills import upsert_bill
from api.services import email_ingest
from api.services.bills import settle_bill_by_account

pytestmark = pytest.mark.asyncio

_EMAIL_MESSAGES_DDL = """
    CREATE TABLE IF NOT EXISTS email_messages (
        id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        gmail_msg_id    TEXT NOT NULL,
        person_id       UUID NOT NULL REFERENCES persons(id),
        status          TEXT NOT NULL DEFAULT 'processed',
        txn_id          UUID REFERENCES transactions(id),
        error           TEXT,
        sender          TEXT,
        subject         TEXT,
        received_at     TIMESTAMPTZ,
        processed_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (person_id, gmail_msg_id)
    )
"""
# ingest_events is provisioned by the shared tests/api/conftest.py::create_tables
# fixture (fresh per test, via db_session) — not managed here. email_messages has
# no ORM model and no shared fixture, so it's the only raw table this file owns.


@pytest_asyncio.fixture(autouse=True)
async def _email_messages_table(db_session):
    await db_session.execute(text("DROP TABLE IF EXISTS email_messages CASCADE"))
    await db_session.execute(text(_EMAIL_MESSAGES_DDL))
    await db_session.commit()
    yield
    await db_session.execute(text("DROP TABLE IF EXISTS email_messages CASCADE"))
    await db_session.commit()


class _FakeGmailClient:
    def __init__(self, raw: bytes):
        self._raw = raw
        self.labels_added: list[str] = []

    async def get_raw(self, msg_id: str) -> bytes:
        return self._raw

    async def add_label(self, msg_id: str, label: str) -> None:
        self.labels_added.append(label)


def _reminder_html(category: str, biller: str, amount: str, account_label: str, account_value: str) -> str:
    return f"""
    <html><body>
    <p>Hi Arun, Your {category} bill payment is due on 15 Aug 2026</p>
    <table>
      <tr><td>Due for</td><td>Amount</td></tr>
      <tr>
        <td><table><tr><td><img src="icon.gif"/></td><td><b>{biller}</b></td></tr></table></td>
        <td>₹ {amount}</td>
      </tr>
      <tr><td>{account_label}</td><td>{account_value}</td></tr>
    </table>
    </body></html>
    """


def _success_html(category: str, biller_short: str, paid_amount: str, subscriber_id: str) -> str:
    return f"""
    <html><body>
    <p>Your bill payment of {category.capitalize()} is <span style="color:#058552"> successful.</p>
    <table>
      <tr><td>Paid to</td><td></td></tr>
      <tr><td><img src="icon.gif"/></td><td>{biller_short}</td><td></td></tr>
    </table>
    <table>
      <tr><td>Amount</td><td>₹{paid_amount}</td></tr>
      <tr><td>Paid Amount</td><td>₹{paid_amount}</td></tr>
    </table>
    <table>
      <tr><td>Order Id</td><td>404-1111111-1111111</td></tr>
      <tr><td>Subscriber Id</td><td>{subscriber_id}</td></tr>
      <tr><td>Bharat Connect<br>Reference Number</td><td>BC01TESTREF</td></tr>
      <tr><td>Order date</td><td>15 August 2026</td></tr>
    </table>
    </body></html>
    """


def _build_raw_html_email(sender: str, subject: str, html: str, *, wrong_plaintext: str | None = None) -> bytes:
    msg = email.message.EmailMessage()
    msg["From"] = sender
    msg["Subject"] = subject
    msg["Date"] = "Sat, 15 Aug 2026 06:00:00 +0000"
    if wrong_plaintext is not None:
        msg.set_content(wrong_plaintext)
        msg.add_alternative(html, subtype="html")
    else:
        msg.set_content(html, subtype="html")
    return msg.as_bytes()


async def _make_person(db_session) -> Person:
    person = Person(id=uuid.uuid4(), name="Test")
    db_session.add(person)
    await db_session.commit()
    return person


# ── settle_bill_by_account (unit) ───────────────────────────────────────────

async def test_settle_bill_by_account_marks_matching_bill_paid(db_session):
    person = await _make_person(db_session)
    bill = await upsert_bill(
        db_session, person_id=person.id, kind="utility",
        biller="Test State Power Board ••9998887771",
        due_date=date(2026, 8, 15), amount_due=Decimal("1234.56"),
        source="email",
    )
    await db_session.commit()

    settled = await settle_bill_by_account(
        db_session, person.id, kind="utility", account_ref="9998887771", paid_at=date(2026, 8, 15),
    )
    assert settled is not None
    assert settled.id == bill.id
    assert settled.status == "paid"
    assert settled.paid_txn_id is None  # first-party confirmation, no bank txn link


async def test_settle_bill_by_account_no_match_returns_none(db_session):
    person = await _make_person(db_session)
    result = await settle_bill_by_account(
        db_session, person.id, kind="utility", account_ref="doesnotexist", paid_at=date.today(),
    )
    assert result is None


# ── Amazon Pay reminder → creates a utility bill ────────────────────────────

async def test_amazonpay_reminder_creates_utility_bill(db_session):
    person = await _make_person(db_session)
    html = _reminder_html("electricity", "Test State Power Board", "1234.56", "CA Number", "9998887771")
    raw = _build_raw_html_email(
        "no-reply@amazonpay.in", "Payment Reminder", html,
        wrong_plaintext="We are sorry that your Electricity bill payment for Rs.1234.56 has failed.",
    )
    client = _FakeGmailClient(raw)

    status = await email_ingest.process_message(db_session, client, "msg-reminder-1", person.id)
    assert status == "bill_created"

    res = await db_session.execute(select(Bill).where(Bill.person_id == person.id))
    bills = list(res.scalars())
    assert len(bills) == 1
    assert bills[0].kind == "utility"
    assert bills[0].biller == "Test State Power Board ••9998887771"
    assert bills[0].amount_due == Decimal("1234.56")
    assert bills[0].due_date == date(2026, 8, 15)
    assert bills[0].status == "open"


async def test_amazonpay_cc_reminder_does_not_create_a_bill(db_session):
    """Amazon Pay's own CC bill reminder is already tracked via the CC
    statement pipeline — ingesting it here must not create a duplicate bill."""
    person = await _make_person(db_session)
    html = _reminder_html("Amazon Pay ICICI Bank Credit Card", "Amazon Pay ICICI Bank Credit Card", "5000.00", "Card Number", "XXXX1234")
    raw = _build_raw_html_email("no-reply@amazonpay.in", "Payment Reminder", html)
    client = _FakeGmailClient(raw)

    status = await email_ingest.process_message(db_session, client, "msg-cc-reminder-1", person.id)
    assert status == "skipped"

    res = await db_session.execute(select(Bill).where(Bill.person_id == person.id))
    assert list(res.scalars()) == []


async def test_amazonpay_success_email_settles_existing_bill(db_session):
    person = await _make_person(db_session)
    await upsert_bill(
        db_session, person_id=person.id, kind="utility",
        biller="Test State Power Board ••9998887771",
        due_date=date(2026, 8, 15), amount_due=Decimal("1234.56"),
        source="email",
    )
    await db_session.commit()

    html = _success_html("electricity", "TSPB", "1234.56", "9998887771")
    raw = _build_raw_html_email(
        "no-reply@amazonpay.in", "Your Electricity bill payment for Rs.1234.56 is successful", html,
    )
    client = _FakeGmailClient(raw)

    status = await email_ingest.process_message(db_session, client, "msg-success-1", person.id)
    assert status == "reconciled"

    res = await db_session.execute(select(Bill).where(Bill.person_id == person.id))
    bill = res.scalars().one()
    assert bill.status == "paid"
    assert bill.paid_txn_id is None


# ── Airtel ───────────────────────────────────────────────────────────────────

def _airtel_bill_html(amount: str, due: str) -> str:
    return f"""
    <html><body>
    <p>Hi Arun!, your bill</p>
    <p>₹{amount}</p>
    <p>Due on {due}</p>
    <p>PAY BILL NOW</p>
    </body></html>
    """


async def test_airtel_bill_email_creates_utility_bill(db_session):
    person = await _make_person(db_session)
    html = _airtel_bill_html("1178.82", "22 Aug 2026")
    raw = _build_raw_html_email(
        "ebill@airtel.com", "Bill for your Airtel Wi-Fi 01115525064_wifi - Aug'26", html,
    )
    client = _FakeGmailClient(raw)

    status = await email_ingest.process_message(db_session, client, "msg-airtel-bill-1", person.id)
    assert status == "bill_created"

    res = await db_session.execute(select(Bill).where(Bill.person_id == person.id))
    bill = res.scalars().one()
    assert bill.kind == "utility"
    assert bill.biller == "Airtel Wi-Fi ••01115525064_wifi"
    assert bill.amount_due == Decimal("1178.82")
    assert bill.due_date == date(2026, 8, 22)


async def test_airtel_receipt_reconciles_via_amount_match(db_session):
    """Airtel's payment-receipt email carries no account reference — has to
    fall back to the existing amount+date merchant sweep (reconcile_bills),
    unlike Amazon Pay's account-ref-based settle_bill_by_account."""
    person = await _make_person(db_session)
    sav = Holding(
        id=uuid.uuid4(), person_id=person.id, holding_type="savings_account",
        nickname="Axis Sav", institution="Axis", currency="INR",
        is_asset=True, metadata_={},
    )
    db_session.add(sav)
    await upsert_bill(
        db_session, person_id=person.id, kind="utility",
        biller="Airtel Wi-Fi ••01115525064_wifi",
        due_date=date.today(), amount_due=Decimal("1178.82"),
        source="email",
    )
    db_session.add(Transaction(
        id=uuid.uuid4(), account_id=sav.id, person_id=person.id,
        txn_date=date.today(), amount=Decimal("-1178.82"),
        description_raw="UPI-AIRTEL-airtel@upi-PAYMENT",
        txn_type=TxnType.standard, source="sms", source_row_hash=str(uuid.uuid4()),
    ))
    await db_session.commit()

    html = "<html><body><p>Thank you for choosing Airtel. We have received a payment of Rs 1178.82 for your Bill payment | Recharging.</p></body></html>"
    raw = _build_raw_html_email("update@airtel.com", "Here's your Airtel payment receipt!", html)
    client = _FakeGmailClient(raw)

    status = await email_ingest.process_message(db_session, client, "msg-airtel-receipt-1", person.id)
    assert status == "reconciled"

    res = await db_session.execute(select(Bill).where(Bill.person_id == person.id))
    bill = res.scalars().one()
    assert bill.status == "paid"
