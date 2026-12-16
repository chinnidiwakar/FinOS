from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from parsers.bill_email_parser import extract_html_body, parse_onecard_statement_email
from parsers.email_parser import parse_balance_email, parse_email, parse_email_raw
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


def test_federal_onecard_txn_emails():
    files = sorted(Path("sensdata/One").glob("Payment update*.eml"))
    assert len(files) == 3
    amounts = set()
    for eml_path in files:
        parsed = parse_email_raw(
            eml_path.read_bytes(),
            "Federal Bank One Credit Card <no-reply@getonecard.app>",
            "Payment update on your Federal Bank One credit card",
            datetime(2026, 12, 14, 16, 40),
        )
        assert parsed is not None
        assert parsed.bank == "federal"
        assert parsed.account_kind == "cc"
        assert parsed.account_last4 == "3290"
        assert parsed.direction == "debit"
        assert parsed.txn_date == date(2026, 12, 14)
        amounts.add(parsed.amount)
    assert amounts == {Decimal("78.00"), Decimal("240.00"), Decimal("267.00")}


def test_federal_onecard_and_yes_txn_sms():
    one_sms = (
        "Your bill of Rs. 267.00 at Payu Payments Pvt Ltd has been cleared with your "
        "Federal Bank  One Credit Card xxXX3290. To dispute, click: https://1crd.in/OneCrd/HQL"
    )
    p1 = parse_sms(one_sms, "JD-ONECRD-S", datetime(2026, 12, 14, 16, 35))
    assert p1 is not None
    assert p1.bank == "federal"
    assert p1.account_kind == "cc"
    assert p1.account_last4 == "3290"
    assert p1.amount == Decimal("267.00")
    assert p1.merchant == "Payu Payments Pvt Ltd"

    yes_sms = (
        "INR 1,296.82 spent on YES BANK Card X5236 @UPI_AIRTEL 14-12-2026 04:36:29 pm. "
        "Avl Lmt INR 456,346.18. SMS BLKCC 5236 to 9840909000 if not you"
    )
    p2 = parse_sms(yes_sms, "JD-YESBNK-S", datetime(2026, 12, 14, 16, 36))
    assert p2 is not None
    assert p2.bank == "yes"
    assert p2.account_last4 == "5236"
    assert p2.amount == Decimal("1296.82")
    assert p2.merchant == "UPI_AIRTEL"


def test_amazonpay_cashback_email():
    eml_path = Path("sensdata/Emails/Your cashback of ₹35.75 is here! .eml")
    parsed = parse_email_raw(
        eml_path.read_bytes(),
        "Amazon Pay India <no-reply@amazonpay.in>",
        "Your cashback of ₹35.75 is here!",
        datetime(2026, 12, 15, 10, 0),
    )
    assert parsed is not None
    assert parsed.bank == "amazon"
    assert parsed.account_kind == "wallet"
    assert parsed.direction == "credit"
    assert parsed.amount == Decimal("35.75")
    assert parsed.merchant == "Amazon Pay Cashback"


def test_upi_lite_and_atm_transfer_classification():
    from parsers.sms_parser import _classify
    from api.models.transactions import TxnType

    assert _classify("UPI LITE", "Debited towards UPI LITE") == TxnType.transfer
    assert _classify("ATM WDL", "Cash withdrawal at ATM") == TxnType.transfer
