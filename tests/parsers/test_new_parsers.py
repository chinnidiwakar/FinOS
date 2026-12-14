from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from parsers.bill_email_parser import extract_html_body, parse_onecard_statement_email
from parsers.email_parser import parse_balance_email, parse_email
from parsers.federal_onecard_pdf import FederalOneCardPDFParser
from parsers.sms_parser import parse_balance_sms, parse_sms, parse_statement_sms


def test_federal_onecard_pdf_parser():
    pdf_path = Path("sensdata/One/421389_29211459_12_2026.pdf")
    assert FederalOneCardPDFParser.detect(pdf_path)
    parser = FederalOneCardPDFParser()
    summary = parser.statement_summary(pdf_path)
    assert summary is not None
    assert summary.total_due == Decimal("3648.81")
    assert summary.min_due == Decimal("182.44")
    assert summary.due_date == date(2026, 12, 31)
    assert summary.last4 == "3290"

    txns = parser.parse(pdf_path)
    assert len(txns) == 7
    assert sum(-t.amount for t in txns if t.amount < 0) == Decimal("3648.81")
    assert any(t.amount == Decimal("2110.64") for t in txns)


def test_federal_onecard_statement_email():
    eml_path = Path("sensdata/One/Federal Bank One Credit Card statement for December 2026.eml")
    html = extract_html_body(eml_path.read_bytes())
    summary = parse_onecard_statement_email(
        html, "Federal Bank One Credit Card statement for December 2026",
    )
    assert summary is not None
    assert summary.total_due == Decimal("3648.81")
    assert summary.min_due == Decimal("182.44")
    assert summary.due_date == date(2026, 12, 31)


def test_federal_onecard_statement_sms():
    raw = (
        "Your Federal Bank  One Credit Card bill of Rs. 3,648.81 is ready. "
        "Pay by 31 Dec, 2026 via the OneCard app: https://1crd.in/OneCrd/BillDetails"
    )
    summary = parse_statement_sms(raw, "VM-ONECRD-S", datetime(2026, 12, 14, 10, 0))
    assert summary is not None
    assert summary.total_due == Decimal("3648.81")
    assert summary.due_date == date(2026, 12, 31)
    assert summary.last4 is None


def test_icici_statement_sms():
    raw = (
        "ICICI Bank Credit Card XX0001 Statement is sent to ch**********r5@gmail.com. "
        "Total of Rs 1,176.09 or minimum of Rs 100.00 is due by 23-DEC-26."
    )
    summary = parse_statement_sms(raw, "JD-ICICIT-S", datetime(2026, 12, 12, 21, 53))
    assert summary is not None
    assert summary.last4 == "0001"
    assert summary.total_due == Decimal("1176.09")
    assert summary.min_due == Decimal("100.00")
    assert summary.due_date == date(2026, 12, 23)


def test_axis_cashback_sms():
    raw = (
        "Congratulations! INR 10 cashback has been credited to your Airtel Axis Bank Credit Card "
        "no. XX0763 for NOV'26 spends. Break-up: 25% cashback on eligible Airtel spends: INR 0, "
        "10% cashback on eligible Airtel spends: INR 0, 1% regular cashback on other spends: INR 10."
    )
    parsed = parse_sms(raw, "AX-AXISBK-S", datetime(2026, 12, 9, 15, 44))
    assert parsed is not None
    assert parsed.bank == "axis"
    assert parsed.account_kind == "cc"
    assert parsed.account_last4 == "0763"
    assert parsed.direction == "credit"
    assert parsed.amount == Decimal("10")


def test_hdfc_balance_sms_and_email():
    sms_raw = (
        "Available Bal in HDFC Bank A/c XX6816 as on yesterday:10-DEC-26 is INR 16,119.56. "
        "Cheques are subject to clearing.For updated A/C Bal dial 18002703333."
    )
    snap_sms = parse_balance_sms(sms_raw, "JD-HDFCBK-S", datetime(2026, 12, 11, 13, 32))
    assert snap_sms is not None
    assert snap_sms.bank == "hdfc"
    assert snap_sms.account_last4 == "6816"
    assert snap_sms.as_of_date == date(2026, 12, 10)
    assert snap_sms.balance == Decimal("16119.56")

    email_raw = (
        b"From: alerts@hdfcbank.bank.in\r\n"
        b"Subject: View: Account update for your HDFC Bank A/c\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n\r\n"
        b"The available balance in your account ending XX6816 is Rs. INR 16,119.56 as of 10-DEC-26."
    )
    snap_email = parse_balance_email(
        email_raw, "alerts@hdfcbank.bank.in",
        "View: Account update for your HDFC Bank A/c",
        datetime(2026, 12, 11, 13, 32),
    )
    assert snap_email is not None
    assert snap_email.account_last4 == "6816"
    assert snap_email.as_of_date == date(2026, 12, 10)
    assert snap_email.balance == Decimal("16119.56")


def test_amazonpay_wallet_email():
    body = (
        "Hi Chinni, Your payment to SWIGGY is Approved. Amount: ₹423.0 "
        "Payment date: Sunday, 13 December, 2026 12:37:02 PM IST"
    )
    parsed = parse_email(
        body,
        "Amazon Pay India <no-reply@amazonpay.in>",
        "Your payment of ₹ 423.0 to SWIGGY was successful",
        datetime(2026, 12, 13, 12, 37),
    )
    assert parsed is not None
    assert parsed.bank == "amazon"
    assert parsed.account_kind == "wallet"
    assert parsed.account_last4 == ""
    assert parsed.direction == "debit"
    assert parsed.amount == Decimal("423.0")
    assert parsed.merchant == "SWIGGY"
