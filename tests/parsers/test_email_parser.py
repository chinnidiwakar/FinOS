"""
Email parser tests — built from real bank email samples.

Real samples sampled via Gmail MCP on 2026-06-06/13:

HDFC CC UPI debit (alerts@hdfcbank.bank.in):
  "Rs.40.00 is debited from your HDFC Bank RuPay Credit Card ending 3410
   and credited to VPA paytm.s292lum@pty (Manoj Kumar) on 04 Jun, 2026.
   UPI transaction reference no.: 615512559581"

Axis Bank savings UPI debit (alerts@axis.bank.in):
  Subject: "INR 50000.00 was debited from your A/c no. XX0129."
  Snippet: "Amount Debited: INR 50000.00 Account Number: XX0129
            Date & Time: 04-06-26, 17:07:50 IST Transaction Info: UPI/"

Axis Bank CC purchase (alerts@axis.bank.in):
  Subject: "INR 1039.2 spent on credit card no. XX5184"
  Snippet: "Transaction Amount: INR 1039.2 Merchant Name: BLINKIT
            Axis Bank Credit Card No. XX5184 Date ..."

Axis Bank NEFT credit (AxisBank.Alerts@axis.bank.in):
  "Your NEFT Txn. with Ref. no AXOMB11802005348 for Rs. 10000.00
   has been credited to beneficiary : Rohan Verma on April 28, 2026"

Axis Burgundy savings debit (alerts@axis.bank.in):
  Subject: "Debit transaction alert for Axis Bank A/c"
  Body:    "A/c no. XX0129 has been debited with INR 10000.00 on 03-06-2026
            07:43:07 IST by ACH-DR-Groww-0000DMK747BGW."

ICICI CC purchase (credit_cards@icici.bank.in):
  Subject: "Transaction alert for your ICICI Bank Credit Card"
  Body:    "Your ICICI Bank Credit Card XX5008 has been used for a transaction
            of INR 631.00 on Jun 06, 2026 at 08:38:51. Info: AMAZON PAY IN E COMMERCE."

ICICI CC payment received (credit_cards@icici.bank.in):
  Subject: "Payment received on your ICICI Bank Credit Card."
  Body:    "We have received payment of INR 18424.00 on your ICICI Bank Credit
            Card account 4315 XXXX XXXX 5008 on 07-Jun-2026."
"""

from datetime import date, datetime
from decimal import Decimal


from parsers.email_parser import parse_email, parse_email_raw

_RECEIVED = datetime(2026, 6, 4, 8, 0, 0)


# ── HDFC CC UPI debit ────────────────────────────────────────────────────────

HDFC_UPI_BODY = (
    "Dear Customer, Greetings from HDFC Bank! "
    "Rs.40.00 is debited from your HDFC Bank RuPay Credit Card ending 3410 "
    "and credited to VPA paytm.s292lum@pty (Manoj Kumar) on 04 Jun, 2026. "
    "UPI transaction reference no.: 615512559581 "
    "If you did not authorize this transaction, please report it."
)
HDFC_SUBJECT = "❗  You have done a UPI txn. Check details!"

# Variant B: simple format with "Paid to <vpa> Date:" (newer production emails)
HDFC_UPI_BODY_VARIANT_B = (
    "Dear Customer, Greetings from HDFC Bank! We're sharing this alert to help you quickly check a recent UPI transaction made using your RuPay Credit Card. Transaction Details: Rs.1286.00 has been debited from your RuPay Credit Card 3410 Paid to paytm-jiomartgrocery@ptybl Date: 14-06-26 "
    "UPI Transaction Reference Number: 725497411610"
)

# Variant C: merchant format with "to <vpa> [WWW MERCHANT] on <date>" (newer production emails)
HDFC_UPI_BODY_VARIANT_C = (
    "Dear Customer, Rs.3167.00 has been debited from your HDFC Bank RuPay Credit Card XX3410 to myntra2.payu@hdfcbank WWW MYNTRA COM on 26-01-26. Your UPI transaction reference number is 602643274707."
)


def test_hdfc_cc_upi_debit_amount():
    r = parse_email(HDFC_UPI_BODY, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r is not None
    assert r.amount == Decimal("40.00")


def test_hdfc_cc_upi_debit_direction():
    r = parse_email(HDFC_UPI_BODY, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.direction == "debit"


def test_hdfc_cc_upi_debit_account():
    r = parse_email(HDFC_UPI_BODY, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.account_last4 == "3410"
    assert r.account_kind == "cc"


def test_hdfc_cc_upi_debit_ref():
    r = parse_email(HDFC_UPI_BODY, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.txn_ref == "615512559581"


def test_hdfc_cc_upi_debit_date():
    r = parse_email(HDFC_UPI_BODY, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.txn_date == date(2026, 6, 4)


def test_hdfc_cc_upi_debit_merchant():
    r = parse_email(HDFC_UPI_BODY, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.merchant == "Manoj Kumar"


def test_hdfc_cc_upi_debit_bank():
    r = parse_email(HDFC_UPI_BODY, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.bank == "hdfc"


def test_hdfc_cc_upi_description_raw_clean():
    r = parse_email(HDFC_UPI_BODY, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert "Dear Customer" not in r.description_raw
    assert "Manoj Kumar" in r.description_raw
    assert "615512559581" in r.description_raw


# Variant A with a hyphenated VPA (e.g. "airtel-billpayment.paytm@ptybl") — the
# original character class [\w.@] excluded "-", silently failing to parse a
# real production email and leaving it stuck as 'skipped' forever.
HDFC_UPI_BODY_HYPHENATED_VPA = (
    "Dear Customer, Greetings from HDFC Bank! "
    "Rs.1178.82 is debited from your HDFC Bank RuPay Credit Card ending 3410 "
    "and credited to VPA airtel-billpayment.paytm@ptybl (Airtel) on 04 Jun, 2026. "
    "UPI transaction reference no.: 615542687961"
)


def test_hdfc_cc_upi_hyphenated_vpa_parses():
    r = parse_email(HDFC_UPI_BODY_HYPHENATED_VPA, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r is not None


def test_hdfc_cc_upi_hyphenated_vpa_merchant():
    r = parse_email(HDFC_UPI_BODY_HYPHENATED_VPA, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.merchant == "Airtel"


def test_hdfc_cc_upi_hyphenated_vpa_amount():
    r = parse_email(HDFC_UPI_BODY_HYPHENATED_VPA, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.amount == Decimal("1178.82")


# ── Savings account-to-account UPI debit (no card/VPA) ───────────────────────

HDFC_UPI_BODY_ACCOUNT_TO_ACCOUNT = (
    "HDFC BANK Dear Customer, Rs.100000.00 has been debited from account 2087 "
    "to account 0051 on 20-05-26.Your UPI transaction reference number is 030990022598. "
    "Please call on 18002586161 to report if this transaction was not authorized by you."
)


def test_hdfc_savings_account_to_account_parses():
    r = parse_email(HDFC_UPI_BODY_ACCOUNT_TO_ACCOUNT, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r is not None


def test_hdfc_savings_account_to_account_amount():
    r = parse_email(HDFC_UPI_BODY_ACCOUNT_TO_ACCOUNT, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.amount == Decimal("100000.00")


def test_hdfc_savings_account_to_account_last4():
    r = parse_email(HDFC_UPI_BODY_ACCOUNT_TO_ACCOUNT, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.account_last4 == "2087"
    assert r.account_kind == "savings"


def test_hdfc_savings_account_to_account_ref():
    r = parse_email(HDFC_UPI_BODY_ACCOUNT_TO_ACCOUNT, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.txn_ref == "030990022598"


# ── Savings UPI credit ("Account update" subject, July 2026 production emails) ─

HDFC_SAVINGS_CREDIT_SUBJECT = "View: Account update for your HDFC Bank A/c"
HDFC_SAVINGS_CREDIT_BODY = (
    "HDFC BANK Dear Customer, Greetings from HDFC Bank! "
    "We're writing to inform you that Rs.22500.00 has been successfully credited "
    "to your HDFC Bank account ending in 2087. "
    "Transaction Details: a. Date: 03-07-26 "
    "b. Sender: VIKRAM CHOPRA (VPA: 9812340005@yescred) "
    "c. UPI Reference No.: 655011195489 "
    "Need Help? India (Toll-Free): 1800 258 6161"
)
_CREDIT_RECEIVED = datetime(2026, 7, 3, 3, 0, 0)


def test_hdfc_savings_credit_parses():
    r = parse_email(HDFC_SAVINGS_CREDIT_BODY, "alerts@hdfcbank.bank.in", HDFC_SAVINGS_CREDIT_SUBJECT, _CREDIT_RECEIVED)
    assert r is not None


def test_hdfc_savings_credit_direction():
    r = parse_email(HDFC_SAVINGS_CREDIT_BODY, "alerts@hdfcbank.bank.in", HDFC_SAVINGS_CREDIT_SUBJECT, _CREDIT_RECEIVED)
    assert r.direction == "credit"


def test_hdfc_savings_credit_amount():
    r = parse_email(HDFC_SAVINGS_CREDIT_BODY, "alerts@hdfcbank.bank.in", HDFC_SAVINGS_CREDIT_SUBJECT, _CREDIT_RECEIVED)
    assert r.amount == Decimal("22500.00")


def test_hdfc_savings_credit_last4():
    r = parse_email(HDFC_SAVINGS_CREDIT_BODY, "alerts@hdfcbank.bank.in", HDFC_SAVINGS_CREDIT_SUBJECT, _CREDIT_RECEIVED)
    assert r.account_last4 == "2087"
    assert r.account_kind == "savings"


def test_hdfc_savings_credit_merchant():
    r = parse_email(HDFC_SAVINGS_CREDIT_BODY, "alerts@hdfcbank.bank.in", HDFC_SAVINGS_CREDIT_SUBJECT, _CREDIT_RECEIVED)
    assert r.merchant == "VIKRAM CHOPRA"


def test_hdfc_savings_credit_ref():
    r = parse_email(HDFC_SAVINGS_CREDIT_BODY, "alerts@hdfcbank.bank.in", HDFC_SAVINGS_CREDIT_SUBJECT, _CREDIT_RECEIVED)
    assert r.txn_ref == "655011195489"


def test_hdfc_savings_credit_date():
    r = parse_email(HDFC_SAVINGS_CREDIT_BODY, "alerts@hdfcbank.bank.in", HDFC_SAVINGS_CREDIT_SUBJECT, _CREDIT_RECEIVED)
    assert r.txn_date == date(2026, 7, 3)


# ── Variant B tests: "Paid to <vpa> Date:" format (newer production emails) ───

def test_hdfc_cc_upi_variant_b_parses():
    """Newer HDFC UPI emails with 'Paid to VPA Date' format should parse."""
    r = parse_email(HDFC_UPI_BODY_VARIANT_B, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r is not None

def test_hdfc_cc_upi_variant_b_amount():
    r = parse_email(HDFC_UPI_BODY_VARIANT_B, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.amount == Decimal("1286.00")

def test_hdfc_cc_upi_variant_b_last4():
    r = parse_email(HDFC_UPI_BODY_VARIANT_B, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.account_last4 == "3410"

def test_hdfc_cc_upi_variant_b_merchant():
    """Merchant should be the VPA in variant B."""
    r = parse_email(HDFC_UPI_BODY_VARIANT_B, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.merchant == "paytm-jiomartgrocery@ptybl"

def test_hdfc_cc_upi_variant_b_date():
    r = parse_email(HDFC_UPI_BODY_VARIANT_B, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.txn_date == date(2026, 6, 14)

def test_hdfc_cc_upi_variant_b_ref():
    r = parse_email(HDFC_UPI_BODY_VARIANT_B, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.txn_ref == "725497411610"


# ── Variant C tests: "to <vpa> [WWW MERCHANT] on <date>" format ─────────────

def test_hdfc_cc_upi_variant_c_parses():
    """Newer HDFC UPI emails with 'to VPA WWW MERCHANT' format should parse."""
    r = parse_email(HDFC_UPI_BODY_VARIANT_C, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r is not None

def test_hdfc_cc_upi_variant_c_amount():
    r = parse_email(HDFC_UPI_BODY_VARIANT_C, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.amount == Decimal("3167.00")

def test_hdfc_cc_upi_variant_c_last4():
    r = parse_email(HDFC_UPI_BODY_VARIANT_C, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.account_last4 == "3410"

def test_hdfc_cc_upi_variant_c_merchant():
    """Merchant should be the VPA in variant C."""
    r = parse_email(HDFC_UPI_BODY_VARIANT_C, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.merchant == "myntra2.payu@hdfcbank"

def test_hdfc_cc_upi_variant_c_date():
    r = parse_email(HDFC_UPI_BODY_VARIANT_C, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.txn_date == date(2026, 1, 26)

def test_hdfc_cc_upi_variant_c_ref():
    r = parse_email(HDFC_UPI_BODY_VARIANT_C, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.txn_ref == "602643274707"


# Variant C with a hyphenated merchant name (e.g. "Maiz Mexican Kitchen -
# Whitefield") — the merchant character class [\w\s] excluded "-", silently
# failing to parse a real production email.
HDFC_UPI_BODY_VARIANT_C_HYPHENATED_MERCHANT = (
    "Dear Customer, Rs.356.00 has been debited from your HDFC Bank RuPay Credit Card XX3410 "
    "to paytm.s1k09xe@pty Maiz Mexican Kitchen - Whitefield on 06-05-26. "
    "Your UPI transaction reference number is 612622882772."
)


def test_hdfc_cc_upi_variant_c_hyphenated_merchant_parses():
    r = parse_email(HDFC_UPI_BODY_VARIANT_C_HYPHENATED_MERCHANT, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r is not None


def test_hdfc_cc_upi_variant_c_hyphenated_merchant_amount():
    r = parse_email(HDFC_UPI_BODY_VARIANT_C_HYPHENATED_MERCHANT, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.amount == Decimal("356.00")


# Variant B with new "(ending XXXX)" card format (July 2026 production emails).
HDFC_UPI_BODY_VARIANT_B_ENDING = (
    "Dear Customer, Greetings from HDFC Bank! "
    "We're sharing this alert to help you quickly check a recent UPI transaction made using your RuPay Credit Card. "
    "Transaction Details: Rs.224.00 has been debited from your RuPay Credit Card (ending 3410) "
    "Paid to q384401516@ybl Date: 03-07-26 "
    "UPI Transaction Reference Number: 618453042624"
)


def test_hdfc_cc_upi_variant_b_ending_parses():
    r = parse_email(HDFC_UPI_BODY_VARIANT_B_ENDING, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r is not None


def test_hdfc_cc_upi_variant_b_ending_amount():
    r = parse_email(HDFC_UPI_BODY_VARIANT_B_ENDING, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.amount == Decimal("224.00")


def test_hdfc_cc_upi_variant_b_ending_last4():
    r = parse_email(HDFC_UPI_BODY_VARIANT_B_ENDING, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.account_last4 == "3410"


def test_hdfc_cc_upi_variant_b_ending_merchant():
    r = parse_email(HDFC_UPI_BODY_VARIANT_B_ENDING, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.merchant == "q384401516@ybl"


def test_hdfc_cc_upi_variant_b_ending_ref():
    r = parse_email(HDFC_UPI_BODY_VARIANT_B_ENDING, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.txn_ref == "618453042624"


def test_hdfc_cc_upi_variant_b_ending_date():
    r = parse_email(HDFC_UPI_BODY_VARIANT_B_ENDING, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, _RECEIVED)
    assert r.txn_date == date(2026, 7, 3)


# HTML-only email with whitespace-only text/plain part — extract_email_body()
# must fall through to text/html even though text/plain payload is non-empty.
def test_extract_email_body_html_only_with_whitespace_plain():
    from parsers.email_parser import extract_email_body
    raw = (
        "MIME-Version: 1.0\r\n"
        "Content-Type: multipart/alternative; boundary=\"b\"\r\n"
        "\r\n"
        "--b\r\n"
        "Content-Type: text/plain; charset=utf-8\r\n"
        "\r\n"
        "   \r\n"
        "--b\r\n"
        "Content-Type: text/html; charset=utf-8\r\n"
        "\r\n"
        "<html><body><p>Rs.224.00 has been debited from your RuPay Credit Card (ending 3410) "
        "Paid to q384401516@ybl Date: 03-07-26</p></body></html>\r\n"
        "--b--\r\n"
    ).encode()
    result = extract_email_body(raw)
    assert "224.00" in result
    assert "3410" in result


# ── Axis savings UPI debit ───────────────────────────────────────────────────

AXIS_SAV_SUBJECT = "INR 50000.00 was debited from your A/c no. XX0129."
AXIS_SAV_BODY = (
    "Dear Rohan Verma, Here's the summary of your transaction: "
    "Amount Debited: INR 50000.00 Account Number: XX0129 "
    "Date & Time: 04-06-26, 17:07:50 IST Transaction Info: UPI/DR/533766532521/payee"
)


def test_axis_savings_upi_debit_amount():
    r = parse_email(AXIS_SAV_BODY, "alerts@axis.bank.in", AXIS_SAV_SUBJECT, _RECEIVED)
    assert r is not None
    assert r.amount == Decimal("50000.00")


def test_axis_savings_upi_debit_direction():
    r = parse_email(AXIS_SAV_BODY, "alerts@axis.bank.in", AXIS_SAV_SUBJECT, _RECEIVED)
    assert r.direction == "debit"


def test_axis_savings_upi_debit_account():
    r = parse_email(AXIS_SAV_BODY, "alerts@axis.bank.in", AXIS_SAV_SUBJECT, _RECEIVED)
    assert r.account_last4 == "0129"
    assert r.account_kind == "savings"


def test_axis_savings_upi_debit_ref():
    r = parse_email(AXIS_SAV_BODY, "alerts@axis.bank.in", AXIS_SAV_SUBJECT, _RECEIVED)
    # UPI/DR/533766532521 in body → extract_reference picks it up
    assert r.txn_ref == "533766532521"


# ── Axis CC purchase ─────────────────────────────────────────────────────────

AXIS_CC_SUBJECT = "INR 1039.2 spent on credit card no. XX5184"
AXIS_CC_BODY = (
    "Dear Rohan Verma, Here's the summary of your Axis Bank Credit Card Transaction: "
    "Transaction Amount: INR 1039.2 Merchant Name: BLINKIT "
    "Axis Bank Credit Card No. XX5184 Date & Time: 06-06-26, 09:52:21"
)


def test_axis_cc_purchase_amount():
    r = parse_email(AXIS_CC_BODY, "alerts@axis.bank.in", AXIS_CC_SUBJECT, _RECEIVED)
    assert r is not None
    assert r.amount == Decimal("1039.2")


def test_axis_cc_purchase_direction():
    r = parse_email(AXIS_CC_BODY, "alerts@axis.bank.in", AXIS_CC_SUBJECT, _RECEIVED)
    assert r.direction == "debit"


def test_axis_cc_purchase_account():
    r = parse_email(AXIS_CC_BODY, "alerts@axis.bank.in", AXIS_CC_SUBJECT, _RECEIVED)
    assert r.account_last4 == "5184"
    assert r.account_kind == "cc"


def test_axis_cc_purchase_merchant():
    r = parse_email(AXIS_CC_BODY, "alerts@axis.bank.in", AXIS_CC_SUBJECT, _RECEIVED)
    assert r.merchant == "BLINKIT"


# ── Axis NEFT credit ─────────────────────────────────────────────────────────

AXIS_NEFT_SUBJECT = "Your NEFT/RTGS transaction is successful"
AXIS_NEFT_BODY = (
    "Dear Customer, Thank you for banking with us. "
    "Your NEFT Txn. with Ref. no AXOMB11802005348 for Rs. 10000.00 "
    "has been credited to beneficiary : Rohan Verma on April 28, 2026 at 06:32:47 Hrs."
)


def test_axis_neft_credit_amount():
    r = parse_email(AXIS_NEFT_BODY, "AxisBank.Alerts@axis.bank.in", AXIS_NEFT_SUBJECT, _RECEIVED)
    assert r is not None
    assert r.amount == Decimal("10000.00")


def test_axis_neft_credit_direction():
    r = parse_email(AXIS_NEFT_BODY, "AxisBank.Alerts@axis.bank.in", AXIS_NEFT_SUBJECT, _RECEIVED)
    assert r.direction == "credit"


def test_axis_neft_credit_ref():
    r = parse_email(AXIS_NEFT_BODY, "AxisBank.Alerts@axis.bank.in", AXIS_NEFT_SUBJECT, _RECEIVED)
    assert r.txn_ref is not None
    assert "AXOMB11802005348" in r.txn_ref


def test_axis_neft_credit_date():
    r = parse_email(AXIS_NEFT_BODY, "AxisBank.Alerts@axis.bank.in", AXIS_NEFT_SUBJECT, _RECEIVED)
    assert r.txn_date == date(2026, 4, 28)


# ── Non-transaction emails are filtered out ──────────────────────────────────

def test_marketing_email_returns_none():
    r = parse_email(
        "Dear Customer, upgrade to Kotak811 Super Savings Account!",
        "retailproducts@mail.kotakalert.bank.in",
        "Upgrade alert: Meet Kotak811 Super",
        _RECEIVED,
    )
    assert r is None


def test_unknown_sender_returns_none():
    r = parse_email(
        "Rs.500.00 is debited from your account",
        "noreply@somebank.com",
        "Transaction alert",
        _RECEIVED,
    )
    assert r is None


# ── Axis Burgundy savings debit (body-based) ─────────────────────────────────
# Real sample: Gmail MCP 2026-06-13, thread 19e8b4318015bbef

AXIS_BURGUNDY_SUBJECT = "Debit transaction alert for Axis Bank A/c"
AXIS_BURGUNDY_BODY = (
    "03-06-2026 Dear Rohan Verma, Thank you for banking with us. "
    "We wish to inform you that your A/c no. XX0129 has been debited with INR 10000.00 "
    "on 03-06-2026 07:43:07 IST by ACH-DR-Groww-0000DMK747BGW. "
    "To check your available balance, please click here. "
    "Please SMS BLOCKALL <Space> <Cust ID> to +91 9951860002 if the transaction "
    "has not been initiated by you."
)
_RECEIVED_BURGUNDY = datetime(2026, 6, 3, 2, 14, 50)


def test_axis_burgundy_debit_amount():
    r = parse_email(AXIS_BURGUNDY_BODY, "alerts@axis.bank.in", AXIS_BURGUNDY_SUBJECT, _RECEIVED_BURGUNDY)
    assert r is not None
    assert r.amount == Decimal("10000.00")


def test_axis_burgundy_debit_direction():
    r = parse_email(AXIS_BURGUNDY_BODY, "alerts@axis.bank.in", AXIS_BURGUNDY_SUBJECT, _RECEIVED_BURGUNDY)
    assert r.direction == "debit"


def test_axis_burgundy_debit_account():
    r = parse_email(AXIS_BURGUNDY_BODY, "alerts@axis.bank.in", AXIS_BURGUNDY_SUBJECT, _RECEIVED_BURGUNDY)
    assert r.account_last4 == "0129"
    assert r.account_kind == "savings"


def test_axis_burgundy_debit_bank():
    r = parse_email(AXIS_BURGUNDY_BODY, "alerts@axis.bank.in", AXIS_BURGUNDY_SUBJECT, _RECEIVED_BURGUNDY)
    assert r.bank == "axis"


def test_axis_burgundy_debit_date():
    r = parse_email(AXIS_BURGUNDY_BODY, "alerts@axis.bank.in", AXIS_BURGUNDY_SUBJECT, _RECEIVED_BURGUNDY)
    assert r.txn_date == date(2026, 6, 3)


# ── ICICI CC purchase ────────────────────────────────────────────────────────
# Real sample: Gmail MCP 2026-06-13, thread 19e9d7dcc0af795e

ICICI_CC_SUBJECT = "Transaction alert for your ICICI Bank Credit Card"
ICICI_CC_BODY = (
    "Dear Customer, "
    "Your ICICI Bank Credit Card XX5008 has been used for a transaction of INR 631.00 "
    "on Jun 06, 2026 at 08:38:51. Info: AMAZON PAY IN E COMMERCE. "
    "The Available Credit Limit on your card is INR 2,86,147.00 and Total Credit Limit "
    "is INR 3,32,000.00. "
    "In case you have not done this transaction, to report it please call on 18002662."
)
_RECEIVED_ICICI = datetime(2026, 6, 6, 15, 9, 8)


def test_icici_cc_purchase_amount():
    r = parse_email(ICICI_CC_BODY, "credit_cards@icici.bank.in", ICICI_CC_SUBJECT, _RECEIVED_ICICI)
    assert r is not None
    assert r.amount == Decimal("631.00")


def test_icici_cc_purchase_direction():
    r = parse_email(ICICI_CC_BODY, "credit_cards@icici.bank.in", ICICI_CC_SUBJECT, _RECEIVED_ICICI)
    assert r.direction == "debit"


def test_icici_cc_purchase_account():
    r = parse_email(ICICI_CC_BODY, "credit_cards@icici.bank.in", ICICI_CC_SUBJECT, _RECEIVED_ICICI)
    assert r.account_last4 == "5008"
    assert r.account_kind == "cc"


def test_icici_cc_purchase_bank():
    r = parse_email(ICICI_CC_BODY, "credit_cards@icici.bank.in", ICICI_CC_SUBJECT, _RECEIVED_ICICI)
    assert r.bank == "icici"


def test_icici_cc_purchase_merchant():
    r = parse_email(ICICI_CC_BODY, "credit_cards@icici.bank.in", ICICI_CC_SUBJECT, _RECEIVED_ICICI)
    assert r.merchant == "AMAZON PAY IN E COMMERCE"


def test_icici_cc_purchase_date():
    r = parse_email(ICICI_CC_BODY, "credit_cards@icici.bank.in", ICICI_CC_SUBJECT, _RECEIVED_ICICI)
    assert r.txn_date == date(2026, 6, 6)


# ── ICICI CC payment received ─────────────────────────────────────────────────
# Real sample: Gmail MCP 2026-06-13, thread 19ea15ad1eead34d

ICICI_PAY_SUBJECT = "Payment received on your ICICI Bank Credit Card."
ICICI_PAY_BODY = (
    "Dear Customer, Jun 07,2026 Greetings from ICICI Bank! "
    "We have received payment of INR 18424.00 on your ICICI Bank Credit Card account "
    "4315 XXXX XXXX 5008 on 07-Jun-2026. "
    "Looking forward to more opportunities to serve you."
)
_RECEIVED_ICICI_PAY = datetime(2026, 6, 7, 9, 8, 44)


def test_icici_cc_payment_received_amount():
    r = parse_email(ICICI_PAY_BODY, "credit_cards@icici.bank.in", ICICI_PAY_SUBJECT, _RECEIVED_ICICI_PAY)
    assert r is not None
    assert r.amount == Decimal("18424.00")


def test_icici_cc_payment_received_direction():
    r = parse_email(ICICI_PAY_BODY, "credit_cards@icici.bank.in", ICICI_PAY_SUBJECT, _RECEIVED_ICICI_PAY)
    assert r.direction == "credit"


def test_icici_cc_payment_received_txn_type():
    r = parse_email(ICICI_PAY_BODY, "credit_cards@icici.bank.in", ICICI_PAY_SUBJECT, _RECEIVED_ICICI_PAY)
    assert r.txn_type.value == "cc_payment"


def test_icici_cc_payment_received_account():
    r = parse_email(ICICI_PAY_BODY, "credit_cards@icici.bank.in", ICICI_PAY_SUBJECT, _RECEIVED_ICICI_PAY)
    assert r.account_last4 == "5008"


# ── ICICI CC purchase, foreign currency (forex swipe) ──────────────────────────
# Real sample: ingest_events 2026-07-12, credit_cards@icici.bank.in

ICICI_USD_SUBJECT = "Transaction alert for your ICICI Bank Credit Card"
ICICI_USD_BODY = (
    "ICICI Bank Online Dear Customer, "
    "Your ICICI Bank Credit Card XX5008 has been used for a transaction of USD 139.08 "
    "on Jul 13, 2026 at 12:40:23. Info: SM.NORD* VPNCOM. "
    "The Available Credit Limit on your card is INR 3,03,512.25 and Total Credit Limit "
    "is INR 3,32,000.00."
)
_RECEIVED_ICICI_USD = datetime(2026, 7, 12, 19, 14, 43)


def test_icici_usd_purchase_amount():
    r = parse_email(ICICI_USD_BODY, "credit_cards@icici.bank.in", ICICI_USD_SUBJECT, _RECEIVED_ICICI_USD)
    assert r is not None
    # Forex transactions keep INR amount at 0.00 until statement settles,
    # and carry the foreign currency + amount in dedicated fx_* fields.
    assert r.amount == Decimal("0.00")
    assert r.fx_currency == "USD"
    assert r.fx_amount == Decimal("139.08")


def test_icici_usd_purchase_direction():
    r = parse_email(ICICI_USD_BODY, "credit_cards@icici.bank.in", ICICI_USD_SUBJECT, _RECEIVED_ICICI_USD)
    assert r.direction == "debit"


def test_icici_usd_purchase_account():
    r = parse_email(ICICI_USD_BODY, "credit_cards@icici.bank.in", ICICI_USD_SUBJECT, _RECEIVED_ICICI_USD)
    assert r.account_last4 == "5008"


def test_icici_usd_purchase_merchant_tagged():
    # Tagged so it reads as forex, not real INR spend, in the ledger.
    r = parse_email(ICICI_USD_BODY, "credit_cards@icici.bank.in", ICICI_USD_SUBJECT, _RECEIVED_ICICI_USD)
    assert r.merchant == "[USD] SM.NORD* VPNCOM"


def test_icici_usd_purchase_date():
    r = parse_email(ICICI_USD_BODY, "credit_cards@icici.bank.in", ICICI_USD_SUBJECT, _RECEIVED_ICICI_USD)
    assert r.txn_date == date(2026, 7, 13)


# ── ICICI Standing Instruction (auto-pay, e.g. Netflix) ────────────────────────
# Real samples: ingest_events 2026-07-16 (processed) and 2026-07-11 (upcoming),
# cards@icici.bank.in

ICICI_SI_SUCCESS_SUBJECT = "Transaction Success notification for Standing Instruction on your ICICI Bank Credit Card "
ICICI_SI_SUCCESS_BODY = (
    "ICICI Bank Online Dear Customer, "
    "We have successfully processed your payment of INR 499.00 towards NETFLIX, "
    "with Standing Instruction WT72qrGfoA, on 16/07/2026, through your ICICI Bank "
    "Credit Card 5008. Click here to manage your Standing Instructions. "
    "Sincerely, ICICI Bank Limited."
)
_RECEIVED_ICICI_SI = datetime(2026, 7, 16, 3, 9, 43)

ICICI_SI_UPCOMING_SUBJECT = "Upcoming payment notification: Standing Instructions on your ICICI Bank Credit Card "
ICICI_SI_UPCOMING_BODY = (
    "ICICI Bank Online Dear Customer, "
    "Your payment of INR 499.00 towards NETFLIX through Standing Instruction WT72qrGfoA "
    "is due on 14/07/2026 and will be debited from your ICICI Bank Credit Card 5008. "
    "Click here to cancel this Debit or your Standing Instruction."
)
_RECEIVED_ICICI_SI_UPCOMING = datetime(2026, 7, 11, 22, 54, 43)


def test_icici_si_success_amount():
    r = parse_email(ICICI_SI_SUCCESS_BODY, "cards@icici.bank.in", ICICI_SI_SUCCESS_SUBJECT, _RECEIVED_ICICI_SI)
    assert r is not None
    assert r.amount == Decimal("499.00")


def test_icici_si_success_direction():
    r = parse_email(ICICI_SI_SUCCESS_BODY, "cards@icici.bank.in", ICICI_SI_SUCCESS_SUBJECT, _RECEIVED_ICICI_SI)
    assert r.direction == "debit"


def test_icici_si_success_account():
    r = parse_email(ICICI_SI_SUCCESS_BODY, "cards@icici.bank.in", ICICI_SI_SUCCESS_SUBJECT, _RECEIVED_ICICI_SI)
    assert r.account_last4 == "5008"
    assert r.account_kind == "cc"


def test_icici_si_success_merchant():
    r = parse_email(ICICI_SI_SUCCESS_BODY, "cards@icici.bank.in", ICICI_SI_SUCCESS_SUBJECT, _RECEIVED_ICICI_SI)
    assert r.merchant == "NETFLIX"


def test_icici_si_success_date():
    r = parse_email(ICICI_SI_SUCCESS_BODY, "cards@icici.bank.in", ICICI_SI_SUCCESS_SUBJECT, _RECEIVED_ICICI_SI)
    assert r.txn_date == date(2026, 7, 16)


def test_icici_si_success_ref_is_none():
    # The Standing Instruction id is a recurring mandate id, not a per-txn ref —
    # using it would collapse every month's payment into one row via Tier-0 dedup.
    r = parse_email(ICICI_SI_SUCCESS_BODY, "cards@icici.bank.in", ICICI_SI_SUCCESS_SUBJECT, _RECEIVED_ICICI_SI)
    assert r.txn_ref is None


def test_icici_si_upcoming_returns_none():
    # Forward-looking reminder, not yet a real transaction.
    r = parse_email(
        ICICI_SI_UPCOMING_BODY, "cards@icici.bank.in", ICICI_SI_UPCOMING_SUBJECT, _RECEIVED_ICICI_SI_UPCOMING
    )
    assert r is None


# ── Axis Internal Fund Transfer (dividend/interest credits) ────────────────────
# Real sample: ingest_events 2026-07-06, alerts@axis.bank.in

AXIS_IFT_SUBJECT = "Internal Fund Transfer is initiated with transaction reference no. IFT26187006103"
AXIS_IFT_BODY = (
    "06-07-2026 Dear Sir/Madam, We wish to inform you, ROHAN VERMA, that Internal Fund "
    "Transfer for your A/c no. XX0129 for an amount of INR 56.00 has been initiated with "
    "transaction reference no. IFT26187006103. For further clarification regarding this "
    "transaction, please contact the concerned officials at TATA STEEL LTD DIVIDEND ACCOUNT 2026. "
    "Please note that the time taken for effective credit in your account is dependent on "
    "settlement time and the time taken by your bank to process the transaction."
)
_RECEIVED_AXIS_IFT = datetime(2026, 7, 6, 3, 42, 57)


def test_axis_ift_amount():
    r = parse_email(AXIS_IFT_BODY, "alerts@axis.bank.in", AXIS_IFT_SUBJECT, _RECEIVED_AXIS_IFT)
    assert r is not None
    assert r.amount == Decimal("56.00")


def test_axis_ift_direction():
    r = parse_email(AXIS_IFT_BODY, "alerts@axis.bank.in", AXIS_IFT_SUBJECT, _RECEIVED_AXIS_IFT)
    assert r.direction == "credit"


def test_axis_ift_account():
    r = parse_email(AXIS_IFT_BODY, "alerts@axis.bank.in", AXIS_IFT_SUBJECT, _RECEIVED_AXIS_IFT)
    assert r.account_last4 == "0129"
    assert r.account_kind == "savings"


def test_axis_ift_merchant():
    r = parse_email(AXIS_IFT_BODY, "alerts@axis.bank.in", AXIS_IFT_SUBJECT, _RECEIVED_AXIS_IFT)
    assert r.merchant == "TATA STEEL LTD DIVIDEND ACCOUNT 2026"


def test_axis_ift_date():
    r = parse_email(AXIS_IFT_BODY, "alerts@axis.bank.in", AXIS_IFT_SUBJECT, _RECEIVED_AXIS_IFT)
    assert r.txn_date == date(2026, 7, 6)


def test_axis_ift_ref():
    r = parse_email(AXIS_IFT_BODY, "alerts@axis.bank.in", AXIS_IFT_SUBJECT, _RECEIVED_AXIS_IFT)
    assert r.txn_ref == "IFT26187006103"


# ── HTML-only email: extract_email_body + parse_email_raw round-trip ──────────

def _make_html_email(html_body: str, sender: str, subject: str) -> bytes:
    """Build a minimal RFC822 HTML-only email (text/html, base64-encoded)."""
    import base64
    b64 = base64.encodebytes(html_body.encode()).decode()
    raw = (
        f"From: {sender}\r\n"
        f"To: test@example.com\r\n"
        f"Subject: {subject}\r\n"
        f"MIME-Version: 1.0\r\n"
        f"Content-Type: text/html; charset=utf-8\r\n"
        f"Content-Transfer-Encoding: base64\r\n"
        f"\r\n"
        f"{b64}"
    )
    return raw.encode()


def test_parse_email_raw_html_only_icici():
    """HTML-only base64 email (no text/plain) must still parse via extract_email_body."""
    html = (
        "<html><body>"
        "<p>Dear Customer, "
        "Your ICICI Bank Credit Card XX5008 has been used for a transaction of INR 999.00 "
        "on Jun 10, 2026 at 10:00:00. Info: SWIGGY ONLINE.</p>"
        "</body></html>"
    )
    raw = _make_html_email(html, "credit_cards@icici.bank.in", ICICI_CC_SUBJECT)
    r = parse_email_raw(raw, "credit_cards@icici.bank.in", ICICI_CC_SUBJECT, _RECEIVED_ICICI)
    assert r is not None
    assert r.amount == Decimal("999.00")
    assert r.account_last4 == "5008"
    assert r.merchant == "SWIGGY ONLINE"


def test_parse_email_raw_html_only_hdfc():
    """HDFC UPI alert (HTML-only) parsed correctly via extraction fix."""
    html = (
        "<html><head><style>body { font-family: Arial; }</style></head><body>"
        "<p>Dear Customer, Greetings from HDFC Bank! "
        "Rs.224.00 is debited from your HDFC Bank RuPay Credit Card ending 3410 "
        "and credited to VPA q384401516@ybl (MANOJ KUMAR YADAV) on 11 Jun, 2026. "
        "UPI transaction reference no.: 616262034640</p>"
        "</body></html>"
    )
    raw = _make_html_email(html, "alerts@hdfcbank.bank.in", HDFC_SUBJECT)
    r = parse_email_raw(raw, "alerts@hdfcbank.bank.in", HDFC_SUBJECT, datetime(2026, 6, 11))
    assert r is not None
    assert r.amount == Decimal("224.00")
    assert r.account_last4 == "3410"
    assert r.txn_ref == "616262034640"


def test_html_stripper_ignores_style_content():
    """Style/script tag content must not bleed into extracted text."""
    html = (
        "<html><head><style>table { width: 100%; } .foo { color: red; }</style></head>"
        "<body><p>Your ICICI Bank Credit Card XX5008 has been used for a transaction of "
        "INR 200.00 on Jun 10, 2026 at 09:00:00. Info: ZOMATO.</p></body></html>"
    )
    raw = _make_html_email(html, "credit_cards@icici.bank.in", ICICI_CC_SUBJECT)
    r = parse_email_raw(raw, "credit_cards@icici.bank.in", ICICI_CC_SUBJECT, _RECEIVED_ICICI)
    assert r is not None
    assert r.amount == Decimal("200.00")
    assert r.merchant == "ZOMATO"


# ── YES BANK Credit Card alert emails ─────────────────────────────────────────

def test_yes_bank_inr_alert_email():
    body = (
        "Dear Customer, Greetings from YES BANK. INR 70.00 has been spent on your "
        "YES BANK Credit Card ending with 5236 at UPI_AL SABA RESTAURANT on "
        "01-12-2026 at 09:46:11 pm. Avl Bal INR 455,472.54."
    )
    r = parse_email(body, "alerts@yes.bank.in", "YES BANK - Transaction Alert", datetime(2026, 12, 1, 21, 46))
    assert r is not None
    assert r.bank == "yes"
    assert r.account_kind == "cc"
    assert r.account_last4 == "5236"
    assert r.direction == "debit"
    assert r.amount == Decimal("70.00")
    assert r.merchant == "UPI_AL SABA RESTAURANT"
    assert r.txn_date == date(2026, 12, 1)
    assert not r.description_raw.startswith("[")


def test_yes_bank_usd_forex_alert_email():
    body = (
        "Dear Customer, Greetings from YES BANK. USD 11.00 has been spent on your "
        "YES BANK Credit Card ending with 6109 at SC* STACKSOCIAL on "
        "01-10-2026 at 11:47:07 am. Avl Bal INR 458,056.77."
    )
    r = parse_email(body, "alerts@yes.bank.in", "YES BANK - Transaction Alert", datetime(2026, 10, 1, 11, 47))
    assert r is not None
    assert r.bank == "yes"
    assert r.account_last4 == "6109"
    assert r.direction == "debit"
    assert r.amount == Decimal("0.00")
    assert r.merchant == "SC* STACKSOCIAL"
    assert r.txn_date == date(2026, 10, 1)
    assert r.description_raw.startswith("[USD 11.00] ")
    assert "Dear Customer" not in r.description_raw


def test_real_icici_and_yes_eml_clean_descriptions():
    from pathlib import Path
    import email
    import email.policy

    icici_eml = Path("sensdata/Emails/Transaction alert for your ICICI Bank Credit Card.eml")
    if icici_eml.exists():
        raw = icici_eml.read_bytes()
        msg = email.message_from_bytes(raw, policy=email.policy.default)
        r = parse_email_raw(raw, str(msg.get("From", "")), str(msg.get("Subject", "")), datetime(2026, 12, 6))
        assert r is not None
        assert r.merchant == "AMAZON PAY IN E COMMERCE"
        assert r.description_raw == "AMAZON PAY IN E COMMERCE - ICICI CC ••0001"

    yes_eml = Path("sensdata/Emails/YES BANK - Transaction Alert.eml")
    if yes_eml.exists():
        raw = yes_eml.read_bytes()
        msg = email.message_from_bytes(raw, policy=email.policy.default)
        r = parse_email_raw(raw, str(msg.get("From", "")), str(msg.get("Subject", "")), datetime(2026, 12, 9))
        assert r is not None
        assert r.merchant == "UPI_VAISHNAVI TIFFINS"
        assert r.description_raw == "UPI_VAISHNAVI TIFFINS - YES BANK CC ••5236"


def test_hdfc_savings_upi_vpa_debit_zerodha_email():
    body = (
        "Dear Customer, Greetings from HDFC Bank! "
        "Rs.5000.00 is debited from your account ending 6816 towards VPA "
        "*****************.brk@validhdfc (NSE ZERODHA COINS) on 10-12-26. "
        "UPI transaction reference no.: 104677989715."
    )
    r = parse_email(
        body,
        "HDFC Bank InstaAlerts <alerts@hdfcbank.bank.in>",
        "You have done a UPI txn. Check details!",
        datetime(2026, 12, 10, 16, 0, 0),
    )
    assert r is not None
    assert r.bank == "hdfc"
    assert r.account_kind == "savings"
    assert r.account_last4 == "6816"
    assert r.direction == "debit"
    assert r.txn_type.value == "investment"
    assert r.amount == Decimal("5000.00")
    assert r.txn_date == date(2026, 12, 10)
    assert r.merchant == "NSE ZERODHA COINS"
    assert r.txn_ref == "104677989715"


def test_hdfc_savings_new_deposit_alert_neft():
    body = (
        "HDFC BANK Dear Customer, You have received a credit in your HDFC Bank account. "
        "Details of the transaction: Amount received: INR 13,499.00 Account: XX1234 "
        "Date: 23-DEC-2026 "
        "Reference Details: NEFT Cr-IFSC0000001-ACME (INDIA) PVT LTD-JANE DOE-CITIN26000000001 "
        "Available Balance: INR 24,224.56 For real-time account balance, please call 1800 270 3333."
    )
    r = parse_email(
        body,
        "HDFC Bank InstaAlerts <alerts@hdfcbank.bank.in>",
        "New Deposit Alert: Check your A/c balance now!",
        datetime(2026, 12, 23, 18, 9, 35),
    )
    assert r is not None
    assert r.bank == "hdfc"
    assert r.account_kind == "savings"
    assert r.account_last4 == "1234"
    assert r.direction == "credit"
    assert r.txn_type.value == "standard"
    assert r.amount == Decimal("13499.00")
    assert r.txn_date == date(2026, 12, 23)
    assert r.merchant == "ACME (INDIA) PVT LTD"
    assert r.txn_ref == "CITIN26000000001"
    assert r.description_raw == "NEFT Cr from ACME (INDIA) PVT LTD - HDFC ••1234 - Ref: CITIN26000000001"


def test_hdfc_savings_new_deposit_alert_generic_ref():
    body = (
        "Dear Customer, You have received a credit in your HDFC Bank account. "
        "Details of the transaction: Amount received: INR 2,500.00 Account: XX1234 "
        "Date: 05-JAN-2027 "
        "Reference Details: CASH DEPOSIT AT BRANCH "
        "Available Balance: INR 26,724.56"
    )
    r = parse_email(
        body,
        "HDFC Bank InstaAlerts <alerts@hdfcbank.bank.in>",
        "New Deposit Alert: Check your A/c balance now!",
        datetime(2027, 1, 5, 10, 0, 0),
    )
    assert r is not None
    assert r.amount == Decimal("2500.00")
    assert r.direction == "credit"
    assert r.txn_date == date(2027, 1, 5)
    assert r.account_last4 == "1234"
    assert r.merchant is None
    assert r.txn_ref is None
    assert "CASH DEPOSIT AT BRANCH" in r.description_raw
