"""
Bill notification email parser tests.

Fixtures are minimal reproductions of the real Amazon Pay (Bharat Connect/BBPS)
and Airtel HTML structures — same tag nesting/label shapes as the real emails,
synthetic amounts/names/account numbers. The Amazon Pay reminder fixture keeps
the real nested-table quirk (biller icon+name nested inside one outer <td>)
since that's exactly what _flat_cells has to survive.
"""

from datetime import date
from decimal import Decimal

from parsers.bill_email_parser import (
    parse_airtel_bill_email,
    parse_airtel_black_bill_email,
    parse_airtel_receipt_amount,
    parse_amazonpay_bill_email,
    parse_onecard_bill_email,
)


def _reminder_html(category: str, biller: str, amount: str, account_label: str, account_value: str, due_sentence: str) -> str:
    return f"""
    <html><body>
    <p>Hi Arun, Your {category} bill payment is {due_sentence}</p>
    <table>
      <tr><td>Due for</td><td>Amount</td></tr>
      <tr>
        <td><table><tr><td><img src="icon.gif"/></td><td><b>{biller}</b></td></tr></table></td>
        <td>₹ {amount}</td>
      </tr>
      <tr><td>{account_label}</td><td>{account_value}</td></tr>
    </table>
    <a href="https://www.amazon.in/rpe/localunsubscribe?useCase={category.capitalize()}">unsubscribe</a>
    </body></html>
    """


def _success_html(category: str, biller_short: str, paid_amount: str, subscriber_id: str, order_id: str, bbps_ref: str, order_date: str) -> str:
    return f"""
    <html><body>
    <p>Your bill payment of {category.capitalize()} is <span style="color:#058552"> successful.</p>
    <table>
      <tr><td>Paid to</td><td></td></tr>
      <tr><td><img src="icon.gif"/></td><td>{biller_short}</td><td></td></tr>
    </table>
    <table>
      <tr><td>Amount</td><td>₹{paid_amount}</td></tr>
      <tr><td>Convenience fee</td><td>₹0</td></tr>
      <tr><td>Paid Amount</td><td>₹{paid_amount}</td></tr>
    </table>
    <table>
      <tr><td>Order Id</td><td>{order_id}</td></tr>
      <tr><td>Subscriber Id</td><td>{subscriber_id}</td></tr>
      <tr><td>Bharat Connect<br>Reference Number</td><td>{bbps_ref}</td></tr>
      <tr><td>Order date</td><td>{order_date}</td></tr>
    </table>
    </body></html>
    """


def test_amazonpay_electricity_reminder_explicit_date():
    html = _reminder_html("electricity", "Test State Power Board", "1234.56", "CA Number", "9998887771", "due on 15 Aug 2026")
    notice = parse_amazonpay_bill_email(html, "Payment Reminder", date(2026, 8, 1))
    assert notice is not None
    assert notice.event == "reminder"
    assert notice.category == "electricity"
    assert notice.biller_name == "Test State Power Board"
    assert notice.account_ref == "9998887771"
    assert notice.amount == Decimal("1234.56")
    assert notice.due_date == date(2026, 8, 15)


def test_amazonpay_reminder_due_tomorrow_has_no_explicit_date():
    html = _reminder_html("electricity", "Test State Power Board", "500.00", "CA Number", "9998887771", "due tomorrow")
    notice = parse_amazonpay_bill_email(html, "Payment Reminder", date(2026, 8, 1))
    assert notice is not None
    assert notice.due_date == date(2026, 8, 2)


def test_amazonpay_reminder_due_today():
    html = _reminder_html("gas", "Test Gas Distributors", "700.00", "Customer ID", "1112223334", "due today")
    notice = parse_amazonpay_bill_email(html, "Payment Reminder", date(2026, 8, 1))
    assert notice is not None
    assert notice.due_date == date(2026, 8, 1)
    assert notice.category == "gas"
    assert notice.account_ref == "1112223334"


def test_amazonpay_credit_card_reminder_is_skipped():
    """Amazon Pay's own CC bill reminder must not become a second 'utility' bill —
    it's already tracked via the CC statement pipeline."""
    html = _reminder_html(
        "Amazon Pay ICICI Bank Credit Card", "Amazon Pay ICICI Bank Credit Card",
        "5000.00", "Card Number", "XXXX1234", "due on 20 Aug 2026",
    )
    notice = parse_amazonpay_bill_email(html, "Payment Reminder", date(2026, 8, 1))
    assert notice is None


def test_amazonpay_unrelated_email_returns_none():
    html = "<html><body><p>Your payment to URBAN COMPANY was Approved</p></body></html>"
    notice = parse_amazonpay_bill_email(html, "Your payment of Rs 249.0 to URBAN COMPANY was successful", date(2026, 8, 1))
    assert notice is None


def test_amazonpay_electricity_payment_successful():
    html = _success_html("electricity", "TSPB", "1234.56", "9998887771", "404-1111111-1111111", "BC01ABCDEF123456", "20 August 2026")
    notice = parse_amazonpay_bill_email(html, "Your Electricity bill payment for Rs.1234.56 is successful", date(2026, 8, 20))
    assert notice is not None
    assert notice.event == "paid"
    assert notice.category == "electricity"
    assert notice.biller_name == "TSPB"
    assert notice.account_ref == "9998887771"
    assert notice.amount == Decimal("1234.56")
    assert notice.paid_at == date(2026, 8, 20)
    assert notice.bbps_ref == "BC01ABCDEF123456"
    assert notice.order_ref == "404-1111111-1111111"


def test_amazonpay_reminder_and_success_share_account_ref():
    """The join key: reminder's account-label value must equal the success email's Subscriber Id."""
    reminder = parse_amazonpay_bill_email(
        _reminder_html("gas", "Test Gas Distributors", "700.00", "Customer ID", "1112223334", "due on 02 Sep 2026"),
        "Payment Reminder", date(2026, 8, 20),
    )
    success = parse_amazonpay_bill_email(
        _success_html("gas", "Test Gas Distributors", "700.00", "1112223334", "404-2222222-2222222", "BC02XYZ", "02 September 2026"),
        "Your Gas bill payment for Rs.700.00 is successful", date(2026, 9, 2),
    )
    assert reminder.account_ref == success.account_ref == "1112223334"


def test_amazonpay_failed_payment_returns_none():
    """A failed attempt doesn't change bill state — the bill stays open."""
    html = _success_html("electricity", "TSPB", "1234.56", "9998887771", "404-1111111-1111111", "BC01ABCDEF123456", "20 August 2026")
    notice = parse_amazonpay_bill_email(html, "Your Electricity bill payment for Rs.1234.56 has failed", date(2026, 8, 20))
    assert notice is None


def _airtel_bill_html(amount: str, due: str) -> str:
    return f"""
    <html><body>
    <p>Hi Arun!, your bill</p>
    <p>₹{amount}</p>
    <p>Due on {due}</p>
    <p>PAY BILL NOW</p>
    </body></html>
    """


def test_airtel_wifi_bill():
    html = _airtel_bill_html("1178.82", "22 Jul 2026")
    notice = parse_airtel_bill_email(html, "Bill for your Airtel Wi-Fi 01115525064_wifi - July'26")
    assert notice is not None
    assert notice.category == "wifi"
    assert notice.biller_name == "Airtel Wi-Fi"
    assert notice.account_ref == "01115525064_wifi"
    assert notice.amount == Decimal("1178.82")
    assert notice.due_date == date(2026, 7, 22)


def test_airtel_mobile_bill():
    html = _airtel_bill_html("529.82", "07 Jul 2026")
    notice = parse_airtel_bill_email(html, "Bill for your Airtel Mobile 88007XXXXX - June'26")
    assert notice is not None
    assert notice.category == "mobile"
    assert notice.account_ref == "88007XXXXX"
    assert notice.amount == Decimal("529.82")
    assert notice.due_date == date(2026, 7, 7)


def test_airtel_bill_wrong_sender_subject_returns_none():
    notice = parse_airtel_bill_email("<html></html>", "Your monthly statement is ready")
    assert notice is None


def test_airtel_receipt_amount():
    html = "<p>We have received a payment of Rs 1178.82 for your Bill payment | Recharging.</p>"
    assert parse_airtel_receipt_amount(html) == Decimal("1178.82")


def test_airtel_receipt_no_amount_found():
    assert parse_airtel_receipt_amount("<p>Thanks for choosing Airtel</p>") is None


# ── Airtel Black (bundled mobile + broadband) ─────────────────────────────────

def _airtel_black_html(amount: str, due_by: str, account_number: str | None = None) -> str:
    """Shaped like the real Airtel Black email's HTML body ("Total amount
    payable: ₹1,296.82 … Due Date: 22 Dec 2026 … Account Number …"). With
    account_number=None the body must not contain a bill number anywhere —
    the no-reference case has to be genuinely referenceless."""
    if account_number:
        intro = f"<p>Hi Chinni Diwakar! your black bill for {account_number}</p>"
        plan = f"<p>Your Plan Airtel Black Plan Account Number {account_number}</p>"
        account_row = f"<tr><td>Account Number</td><td>{account_number}</td></tr>"
    else:
        intro = "<p>Hi Chinni Diwakar! your black bill</p>"
        plan = "<p>Your Plan Airtel Black Plan</p>"
        account_row = ""
    return f"""
    <html><body>
    {intro}
    <p>Total amount payable: ₹{amount}</p>
    <p>Due Date: {due_by}</p>
    {plan}
    <p>Statement Period 11 Nov - 10 Dec Statement Date 12 Dec 2026</p>
    {account_row}
    <a href="https://i.airtel.in/Black_Payment">To view bill breakup &amp; pay, click here</a>
    </body></html>
    """


def test_airtel_black_bill_with_headers():
    """Identity arrives as custom MIME headers; the amount only exists in the body."""
    notice = parse_airtel_black_bill_email(
        _airtel_black_html("1296.82", "22-Dec-2026"),
        "Bill for your Airtel Black account - Dec'26",
        due_date_header="22/12/2026", homes_id_header="10101021655236",
    )
    assert notice is not None
    assert notice.event == "reminder"
    assert notice.category == "wifi"
    assert notice.biller_name == "Airtel Black"
    assert notice.account_ref == "10101021655236"
    assert notice.amount == Decimal("1296.82")
    assert notice.due_date == date(2026, 12, 22)


def test_airtel_black_bill_without_headers_falls_back_to_body():
    notice = parse_airtel_black_bill_email(
        _airtel_black_html("1296.82", "22-Dec-2026", account_number="10101021655236"),
        "Bill for your Airtel Black account - Dec'26",
    )
    assert notice is not None
    assert notice.account_ref == "10101021655236"
    assert notice.amount == Decimal("1296.82")
    assert notice.due_date == date(2026, 12, 22)


def test_airtel_black_bill_preview_text_variant_also_parses():
    """The mail-client preview text uses a different wording ("Bill Amount:
    Rs. X (incl. tax) | Due By: …") — both shapes must parse."""
    html = (
        "<html><body><p>Airtel Black Bill: Your bill for 10101021655236 dated "
        "12-Dec-2026 is ready.</p><p>Bill Amount: Rs. 1296.82 (incl. tax) | "
        "Due By: 22-Dec-2026</p></body></html>"
    )
    notice = parse_airtel_black_bill_email(
        html, "Bill for your Airtel Black account - Dec'26",
        homes_id_header="10101021655236",
    )
    assert notice is not None
    assert notice.amount == Decimal("1296.82")
    assert notice.due_date == date(2026, 12, 22)


def test_airtel_black_bill_wrong_subject_returns_none():
    """The generic Wi-Fi/Mobile path owns those subjects — don't hijack them."""
    notice = parse_airtel_black_bill_email(
        _airtel_black_html("1296.82", "22-Dec-2026"),
        "Bill for your Airtel Wi-Fi 01115525064_wifi - July'26",
        due_date_header="22/12/2026", homes_id_header="10101021655236",
    )
    assert notice is None


def test_airtel_black_bill_missing_amount_returns_none():
    notice = parse_airtel_black_bill_email(
        "<html><body><p>Bill for your Airtel Black account</p></body></html>",
        "Bill for your Airtel Black account - Dec'26",
        due_date_header="22/12/2026", homes_id_header="10101021655236",
    )
    assert notice is None


def test_airtel_black_bill_missing_ref_returns_none():
    notice = parse_airtel_black_bill_email(
        _airtel_black_html("1296.82", "22-Dec-2026"),
        "Bill for your Airtel Black account - Dec'26",
    )
    assert notice is None


# ── OneCard (third-party bill aggregator) ─────────────────────────────────────

def _onecard_bill_html(biller: str, category: str, account: str, amount: str, due_iso: str) -> str:
    return f"""
    <html><body>
    <span>Your {biller} {category} bill for {account} is due in just a few days.
    Please review the details below.</span>
    <span style="font-weight:bold;">Total amount due:&nbsp;₹{amount}</span>
    <span style="font-weight:bold;">Due date:&nbsp;{due_iso}</span>
    <a href="https://onecard.example/pay">Pay Now</a>
    </body></html>
    """


def test_onecard_electricity_bill():
    notice = parse_onecard_bill_email(
        _onecard_bill_html(
            "Southern Power Distribution Company of Telangana Limited",
            "ELECTRICITY", "100336972", "240.0", "2026-12-15",
        ),
        "🚨 Southern Power Distribution Company of Telangana Limited Bill Due Soon",
    )
    assert notice is not None
    assert notice.event == "reminder"
    assert notice.category == "electricity"
    assert notice.biller_name == "Southern Power Distribution Company of Telangana Limited"
    assert notice.account_ref == "100336972"
    assert notice.amount == Decimal("240.0")
    assert notice.due_date == date(2026, 12, 15)


def test_onecard_non_bill_email_returns_none():
    notice = parse_onecard_bill_email(
        "<html><body><p>Your OneCard statement is ready. View your transactions.</p></body></html>",
        "Your OneCard Monthly Statement",
    )
    assert notice is None


def test_onecard_unmapped_category_returns_none():
    """Only categories confirmed from a real sample are mapped."""
    notice = parse_onecard_bill_email(
        _onecard_bill_html("Some Water Board", "WATER", "12345678", "99.00", "2026-12-15"),
        "🚨 Some Water Board Bill Due Soon",
    )
    assert notice is None
