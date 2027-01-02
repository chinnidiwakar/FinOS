"""
SMS parser tests — real sample bodies from ingest_events.

Axis alt-format debit:
  AX-AXISBK-S: "INR 5000.00 debited from A/c no. XX390129 on N I T  5 FA
                10-06-2026 14:03:42 IST. Avl bal: INR 583149.17. Not you?"

Kotak UPI debit:
  AD-KOTAKB-S: "Sent Rs.450.00 from Kotak Bank AC X3703 to krajput10101982@oksbi
                on 11-06-26.UPI Ref 616272697040."
"""

from datetime import date, datetime
from decimal import Decimal

from parsers.sms_parser import parse_sms, parse_statement_sms

_RECV = datetime(2026, 6, 10, 14, 3, 42)


# ── Axis alt-format savings debit (pattern 8) ────────────────────────────────

AXIS_ALT_SMS = (
    "INR 5000.00 debited from A/c no. XX390129 on N I T  5 FA "
    "10-06-2026 14:03:42 IST. Avl bal: INR 583149.17. "
    "Not you? SMS BLOCKCARD XX3551 to +919951860002"
)


def test_axis_alt_debit_amount():
    r = parse_sms(AXIS_ALT_SMS, "AX-AXISBK-S", _RECV)
    assert r is not None
    assert r.amount == Decimal("5000.00")


def test_axis_alt_debit_direction():
    r = parse_sms(AXIS_ALT_SMS, "AX-AXISBK-S", _RECV)
    assert r.direction == "debit"


def test_axis_alt_debit_last4():
    r = parse_sms(AXIS_ALT_SMS, "AX-AXISBK-S", _RECV)
    assert r.account_last4 == "0129"
    assert r.account_kind == "savings"
    assert r.bank == "axis"


def test_axis_alt_debit_date():
    r = parse_sms(AXIS_ALT_SMS, "AX-AXISBK-S", _RECV)
    assert r.txn_date == date(2026, 6, 10)


def test_axis_alt_debit_description_raw_verbatim():
    r = parse_sms(AXIS_ALT_SMS, "AX-AXISBK-S", _RECV)
    assert r.description_raw == AXIS_ALT_SMS


# ── Kotak UPI debit ──────────────────────────────────────────────────────────

KOTAK_UPI_SMS = (
    "Sent Rs.450.00 from Kotak Bank AC X3703 to krajput10101982@oksbi "
    "on 11-06-26.UPI Ref 616272697040. Not you, https://kotak.com/KBANKT/Fraud"
)
_RECV_KOTAK = datetime(2026, 6, 11, 21, 0, 52)


def test_kotak_upi_debit_amount():
    r = parse_sms(KOTAK_UPI_SMS, "AD-KOTAKB-S", _RECV_KOTAK)
    assert r is not None
    assert r.amount == Decimal("450.00")


def test_kotak_upi_debit_direction():
    r = parse_sms(KOTAK_UPI_SMS, "AD-KOTAKB-S", _RECV_KOTAK)
    assert r.direction == "debit"


def test_kotak_upi_debit_last4():
    r = parse_sms(KOTAK_UPI_SMS, "AD-KOTAKB-S", _RECV_KOTAK)
    assert r.account_last4 == "3703"
    assert r.account_kind == "savings"
    assert r.bank == "kotak"


def test_kotak_upi_debit_ref():
    r = parse_sms(KOTAK_UPI_SMS, "AD-KOTAKB-S", _RECV_KOTAK)
    assert r.txn_ref == "616272697040"


def test_kotak_upi_debit_merchant():
    r = parse_sms(KOTAK_UPI_SMS, "AD-KOTAKB-S", _RECV_KOTAK)
    assert r.merchant == "krajput10101982@oksbi"


# ── Axis NACH debit confirmation is skipped (the ACH-DR alert is authoritative) ──
# The "NACH debit towards ... with UMRN ..." SMS is a redundant processing
# confirmation. Its only identifier is the UMRN (a mandate id that repeats every
# month), so it can neither dedup against the per-txn ACH-DR alert nor be stored
# as a unique ref — parsing it produced a duplicate SIP row that also collapsed
# every month into one via the recurring UMRN. It must be skipped.

AXIS_NACH_CONFIRM_SMS = (
    "NACH debit towards Groww for INR 50,000.00 with UMRN UTIB7020203210001340 "
    "has been successfully processed in A/c no. XX0129 today - Axis Bank"
)

# The authoritative per-transaction alert for the same debit (must still parse).
AXIS_ACH_DR_ALERT_SMS = (
    "Debit INR 50000.00\n"
    "Axis Bank A/c XX0129\n"
    "01-06-26 07:30:08\n"
    "ACH-DR-Groww-0000M66W8OC9T\n"
    "WhatsApp BAL to 917036165000"
)
_RECV_NACH = datetime(2026, 6, 1, 7, 30, 8)


def test_axis_nach_confirmation_is_skipped():
    assert parse_sms(AXIS_NACH_CONFIRM_SMS, "AX-AXISBK-S", _RECV_NACH) is None


def test_axis_ach_dr_alert_still_parsed_with_unique_ref():
    r = parse_sms(AXIS_ACH_DR_ALERT_SMS, "AX-AXISBK-S", _RECV_NACH)
    assert r is not None
    assert r.amount == Decimal("50000.00")
    assert r.txn_ref == "0000M66W8OC9T"  # unique per-txn ref, not the UMRN
    assert r.txn_type.value == "investment"


# ── HDFC CC payment received (real sample — was silently dropped, prod incident) ──
# Both SMS below confirm the SAME real-world payment (₹20,106 to card 3410 on
# 17-Jun-2026). Only the Ref#-bearing one carries a usable dedup key, so it's
# parsed as the authoritative cc_payment; the other is a redundant ack and must
# still be skipped. Without parsing the first one, a CC bill paid via a
# third-party app (no originating-account SMS at all) could never auto-reconcile.

HDFC_CC_PAYMENT_WITH_REF_SMS = (
    "HDFC Bank Cardmember, Online Payment of Rs.20106 vide Ref# 168XTFE6M6M25SD "
    "was credited to your card ending 3410 On 17/JUN/2026_value Date 17/JUN/2026"
)
HDFC_CC_PAYMENT_NO_REF_SMS = (
    "DEAR HDFCBANK CARDMEMBER, PAYMENT OF Rs. 20106.00 RECEIVED TOWARDS YOUR "
    "CREDIT CARD ENDING WITH 3410 ON 17-6-2026.YOUR AVAILABLE LIMIT IS RS. 293496.83"
)
_RECV_HDFC_CC = datetime(2026, 6, 18, 14, 26, 52)


def test_hdfc_cc_payment_with_ref_parsed_as_cc_payment():
    r = parse_sms(HDFC_CC_PAYMENT_WITH_REF_SMS, "VM-HDFCBK-S", _RECV_HDFC_CC)
    assert r is not None
    assert r.amount == Decimal("20106")
    assert r.txn_type.value == "cc_payment"
    assert r.direction == "credit"
    assert r.account_last4 == "3410"
    assert r.account_kind == "cc"
    assert r.bank == "hdfc"
    assert r.txn_ref == "168XTFE6M6M25SD"
    assert r.txn_date == date(2026, 6, 17)


def test_hdfc_cc_payment_no_ref_is_skipped_as_redundant():
    assert parse_sms(HDFC_CC_PAYMENT_NO_REF_SMS, "VM-HDFCBK-S", _RECV_HDFC_CC) is None


# ── Axis CC payment received (best-effort regex, no verified real sample yet) ────

AXIS_CC_PAYMENT_SMS = (
    "Payment of INR 2554.20 has been received towards your Axis Bank Credit "
    "Card no. XX5184 on 13-06-26. Thank you."
)
_RECV_AXIS_CC = datetime(2026, 6, 13, 9, 0, 0)


def test_axis_cc_payment_parsed_as_cc_payment():
    r = parse_sms(AXIS_CC_PAYMENT_SMS, "AX-AXISBK-S", _RECV_AXIS_CC)
    assert r is not None
    assert r.amount == Decimal("2554.20")
    assert r.txn_type.value == "cc_payment"
    assert r.direction == "credit"
    assert r.account_last4 == "5184"
    assert r.account_kind == "cc"
    assert r.bank == "axis"


# ── available_balance extraction ─────────────────────────────────────────────

def test_axis_alt_debit_extracts_balance():
    # AXIS_ALT_SMS fixture contains "Avl bal: INR 583149.17"
    r = parse_sms(AXIS_ALT_SMS, "AX-AXISBK-S", _RECV)
    assert r is not None
    assert r.available_balance == Decimal("583149.17")


AXIS_SAVINGS_CREDIT_SMS = (
    "INR 10000.00 credited to A/c no. XX0129 on 01-07-26 at 11:30:00 IST. "
    "Info - UPI/P2A/617000000001/Someone. Chk Bal - WhatsApp 917036165000"
)
_RECV_AXIS_CR = datetime(2026, 7, 1, 11, 30, 0)


def test_axis_savings_credit_no_balance_in_sms():
    # "Chk Bal" is a prompt to check balance, not an amount — should be None
    r = parse_sms(AXIS_SAVINGS_CREDIT_SMS, "AX-AXISBK-S", _RECV_AXIS_CR)
    assert r is not None
    assert r.account_kind == "savings"
    assert r.available_balance is None


HDFC_SAVINGS_CREDIT_SMS = (
    "INR 50000.00 deposited in HDFC Bank A/c XX2087 on 01-Jul-25 for "
    "NEFT-UTIBN62025070100001234.Avl Bal INR 1,23,456.78"
)
_RECV_HDFC_SAV = datetime(2025, 7, 1, 14, 0, 0)


def test_hdfc_savings_credit_extracts_balance():
    r = parse_sms(HDFC_SAVINGS_CREDIT_SMS, "VM-HDFCBK-S", _RECV_HDFC_SAV)
    assert r is not None
    assert r.account_kind == "savings"
    assert r.available_balance == Decimal("123456.78")


def test_hdfc_cc_sms_has_no_balance():
    # CC alerts must never populate available_balance (it would be "Avl Lmt", not "Avl Bal",
    # so _extract_savings_balance won't match — but verify the field is absent)
    r = parse_sms(HDFC_CC_PAYMENT_WITH_REF_SMS, "VM-HDFCBK-S", _RECV_HDFC_CC)
    assert r is not None
    assert r.account_kind == "cc"
    assert r.available_balance is None


# ── Axis "debited towards" mandate format (no account number in SMS) ──────────

AXIS_DEBITED_TOWARDS_INDMONEY = (
    "Your A/c has been debited towards INDmoney for INR 10000.00 on 01-07-26. "
    "522a04377c4a653fe0634dcee10aa074@inhdfc - Axis Bank"
)
AXIS_DEBITED_TOWARDS_GULLAK = (
    "Your A/c has been debited towards Gullak Money for INR 15000.00 on 01-07-26. "
    "50a53ac03bbb5630e0630d27b10a0ec1@ptsbi - Axis Bank"
)
_RECV_AXIS_MANDATE = datetime(2026, 7, 1, 10, 0, 0)


def test_axis_debited_towards_amount_and_direction():
    r = parse_sms(AXIS_DEBITED_TOWARDS_INDMONEY, "AX-AXISBK-S", _RECV_AXIS_MANDATE)
    assert r is not None
    assert r.amount == Decimal("10000.00")
    assert r.direction == "debit"


def test_axis_debited_towards_merchant():
    r = parse_sms(AXIS_DEBITED_TOWARDS_INDMONEY, "AX-AXISBK-S", _RECV_AXIS_MANDATE)
    assert r is not None
    assert r.merchant == "INDmoney"


def test_axis_debited_towards_multiword_merchant():
    r = parse_sms(AXIS_DEBITED_TOWARDS_GULLAK, "AX-AXISBK-S", _RECV_AXIS_MANDATE)
    assert r is not None
    assert r.merchant == "Gullak Money"
    assert r.amount == Decimal("15000.00")


def test_axis_debited_towards_date():
    r = parse_sms(AXIS_DEBITED_TOWARDS_INDMONEY, "AX-AXISBK-S", _RECV_AXIS_MANDATE)
    assert r is not None
    assert r.txn_date == date(2026, 7, 1)


def test_axis_debited_towards_account_and_bank():
    r = parse_sms(AXIS_DEBITED_TOWARDS_INDMONEY, "AX-AXISBK-S", _RECV_AXIS_MANDATE)
    assert r is not None
    assert r.account_last4 == ""
    assert r.account_kind == "savings"
    assert r.bank == "axis"


def test_axis_debited_towards_txn_ref_is_none():
    # VPA is a fixed merchant address, not unique per transaction — cannot dedup on it
    r = parse_sms(AXIS_DEBITED_TOWARDS_INDMONEY, "AX-AXISBK-S", _RECV_AXIS_MANDATE)
    assert r is not None
    assert r.txn_ref is None


def test_axis_debited_towards_classified_as_investment():
    r = parse_sms(AXIS_DEBITED_TOWARDS_INDMONEY, "AX-AXISBK-S", _RECV_AXIS_MANDATE)
    assert r is not None
    assert r.txn_type.value == "investment"


# ── Axis CC swipe, "Spent" wording (pattern 1b) ──────────────────────────────
# Real sample from ingest_events 2026-07-18, AX-AXISBK-S

AXIS_SPENT_SMS = (
    "Spent INR 2\n"
    "Axis Bank Card no. XX1689\n"
    "18-07-26 13:22:06 IST\n"
    "ADANI DIGIT\n"
    "Avl Limit: INR 724998\n"
    "Not you? SMS BLOCK 1689 to 919951860002"
)
_RECV_AXIS_SPENT = datetime(2026, 7, 18, 7, 52, 12)


def test_axis_spent_amount():
    r = parse_sms(AXIS_SPENT_SMS, "AX-AXISBK-S", _RECV_AXIS_SPENT)
    assert r is not None
    assert r.amount == Decimal("2")


def test_axis_spent_direction():
    r = parse_sms(AXIS_SPENT_SMS, "AX-AXISBK-S", _RECV_AXIS_SPENT)
    assert r.direction == "debit"


def test_axis_spent_account():
    r = parse_sms(AXIS_SPENT_SMS, "AX-AXISBK-S", _RECV_AXIS_SPENT)
    assert r.account_last4 == "1689"
    assert r.account_kind == "cc"


def test_axis_spent_merchant():
    r = parse_sms(AXIS_SPENT_SMS, "AX-AXISBK-S", _RECV_AXIS_SPENT)
    assert r.merchant == "ADANI DIGIT"


def test_axis_spent_date():
    r = parse_sms(AXIS_SPENT_SMS, "AX-AXISBK-S", _RECV_AXIS_SPENT)
    assert r.txn_date == date(2026, 7, 18)


def test_axis_spent_sender_cp_variant():
    # CP-AXISBK-S is the same message shape under a different sender ID
    r = parse_sms(AXIS_SPENT_SMS, "CP-AXISBK-S", _RECV_AXIS_SPENT)
    assert r is not None
    assert r.amount == Decimal("2")


# ── Axis CC statement-generated SMS → StatementSummary ───────────────────────
# Real samples from ingest_events 2026-07-13/19, AD-AXISBK-S. Arrives as a
# multi-part SMS; only the first part (with the amounts) is tested here — the
# truncated "Pay at..." continuation part correctly returns None (not tested,
# it's just an unparsed URL fragment with no data to lose).

AXIS_STATEMENT_SMS = (
    "Your statement for Axis Bank Credit Card no. XX5184 is generated.\n"
    "Due on: 01-08-26\n"
    "Total amt: INR  Dr. 1323.1\n"
    "Min amt due: INR  Dr. 100.00\n"
    "Pay at axis.ba"
)
AXIS_STATEMENT_ZERO_SMS = (
    "Your statement for Axis Bank Credit Card no. XX5110 is generated.\n"
    "Due on: 07-08-26\n"
    "Total amt: INR  0.00\n"
    "Min amt due: INR  0.00\n"
    "Pay at axis.bank.in/ccpayn"
)
_RECV_AXIS_STMT = datetime(2026, 7, 13, 12, 8, 42)


def test_axis_statement_sms_total_due():
    r = parse_statement_sms(AXIS_STATEMENT_SMS, "AD-AXISBK-S", _RECV_AXIS_STMT)
    assert r is not None
    assert r.total_due == Decimal("1323.1")


def test_axis_statement_sms_min_due():
    r = parse_statement_sms(AXIS_STATEMENT_SMS, "AD-AXISBK-S", _RECV_AXIS_STMT)
    assert r.min_due == Decimal("100.00")


def test_axis_statement_sms_due_date():
    r = parse_statement_sms(AXIS_STATEMENT_SMS, "AD-AXISBK-S", _RECV_AXIS_STMT)
    assert r.due_date == date(2026, 8, 1)


def test_axis_statement_sms_last4():
    r = parse_statement_sms(AXIS_STATEMENT_SMS, "AD-AXISBK-S", _RECV_AXIS_STMT)
    assert r.last4 == "5184"


def test_axis_statement_sms_zero_balance_still_parses():
    r = parse_statement_sms(AXIS_STATEMENT_ZERO_SMS, "AD-AXISBK-S", _RECV_AXIS_STMT)
    assert r is not None
    assert r.total_due == Decimal("0.00")


def test_axis_statement_sms_url_continuation_returns_none():
    # The truncated second part of the multi-part SMS carries no summary data.
    r = parse_statement_sms(
        "ow\nTo view fees & charges: axis.bank.in/kfs\n"
        "To view/download statement: https://ccm.axis.bank.in/AXISBK/KGz2bSmu",
        "AD-AXISBK-S", _RECV_AXIS_STMT,
    )
    assert r is None


def test_hdfc_statement_generated_sms_returns_none():
    # HDFC's "Statement Generated" SMS is link-only, no amount anywhere —
    # genuinely can't be turned into a bill from this text alone.
    r = parse_statement_sms(
        "Statement Generated:\nFor HDFC Bank Credit Card XX3410.\n"
        "View: https://1.hdfc.bank.in/HDFCBK/a/yac6JT\n"
        "Pay: https://1.hdfc.bank.in/HDFCBK/a/14pn6KF",
        "AD-HDFCBK-S", _RECV_AXIS_STMT,
    )
    assert r is None


# ── YES BANK Credit Card ─────────────────────────────────────────────────────

def test_yes_bank_inr_spend_sms():
    sms = (
        "INR 230.00 spent on YES BANK Card X5236 @UPI_VALUE MART SUPER M "
        "18-10-2026 11:00:17 am. Avl Lmt INR 456,547.77. SMS BLKCC 5236 to 9840909000 if not you"
    )
    r = parse_sms(sms, "VM-YESBNK-S", datetime(2026, 10, 18, 11, 0, 20))
    assert r is not None
    assert r.bank == "yes"
    assert r.account_kind == "cc"
    assert r.account_last4 == "5236"
    assert r.direction == "debit"
    assert r.amount == Decimal("230.00")
    assert r.merchant == "UPI_VALUE MART SUPER M"
    assert r.txn_date == date(2026, 10, 18)
    assert not r.description_raw.startswith("[")


def test_yes_bank_forex_usd_spend_sms():
    sms = (
        "USD 1.36 spent on YES BANK Card X6109 @COMMANDCODE.AI "
        "04-12-2026 07:37:44 am. Avl Lmt INR 458,103.00. SMS BLKCC 6109 to 9840909000 if not you"
    )
    r = parse_sms(sms, "VM-YESBNK-S", datetime(2026, 12, 4, 7, 38, 0))
    assert r is not None
    assert r.bank == "yes"
    assert r.account_last4 == "6109"
    assert r.direction == "debit"
    assert r.amount == Decimal("0.00")
    assert r.merchant == "COMMANDCODE.AI"
    assert r.txn_date == date(2026, 12, 4)
    assert r.description_raw.startswith("[USD 1.36] ")


def test_yes_bank_payment_received_sms():
    sms = (
        "Dear Cardmember, payment of Rs.14,011.95 is received towards your YES BANK "
        "Credit Card ending 5236. It will reflect in your Credit Card within 1-2 working days"
    )
    r = parse_sms(sms, "VM-YESBK-S", datetime(2026, 11, 22, 10, 0, 0))
    assert r is not None
    assert r.bank == "yes"
    assert r.account_last4 == "5236"
    assert r.direction == "credit"
    assert r.txn_type.value == "cc_payment"
    assert r.amount == Decimal("14011.95")


def test_hdfc_savings_upi_debit_zerodha_sms():
    sms = (
        "Sent Rs.5000.00\n"
        "From HDFC Bank A/C *6816\n"
        "To NSE ZERODHA COINS\n"
        "On 10/12/26\n"
        "Ref 104677989715\n"
        "Not You?\n"
        "Call 18002586161/SMS BLOCK UPI to 7308080808"
    )
    r = parse_sms(sms, "JD-HDFCBK-S", datetime(2026, 12, 10, 16, 0, 0))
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


# ── ICICI Bank transaction SMS ───────────────────────────────────────────────

def test_icici_savings_upi_debit():
    sms = (
        "ICICI Bank: Rs 500.00 debited from your A/c XX1234 on 24-Dec-26. "
        "Info: UPI/P2M/512345678901/SWIGGY. Avl Bal: Rs. 10,500.00"
    )
    r = parse_sms(sms, "AD-ICICIBK-S", datetime(2026, 12, 24, 10, 0, 0))
    assert r is not None
    assert r.bank == "icici"
    assert r.account_kind == "savings"
    assert r.account_last4 == "1234"
    assert r.direction == "debit"
    assert r.amount == Decimal("500.00")
    assert r.txn_date == date(2026, 12, 24)
    assert r.txn_ref == "512345678901"
    assert r.available_balance == Decimal("10500.00")


def test_icici_savings_credit_and_4digit_year_date():
    sms = "ICICI Bank: INR 5,000.00 credited to your A/c XX1234 on 27-Dec-2026. Info: NEFT"
    r = parse_sms(sms, "AD-ICICIBK-S", datetime(2026, 12, 27, 9, 0, 0))
    assert r is not None
    assert r.direction == "credit"
    assert r.amount == Decimal("5000.00")
    # DD-MMM-YYYY must not be read as DD-MMM-YY (which would swallow "20" → 2020).
    assert r.txn_date == date(2026, 12, 27)


def test_icici_credit_card_spend_card_first():
    sms = "ICICI Bank Credit Card XX5678 has been used for Rs. 1,234.56 at AMAZON on 24-Dec-26."
    r = parse_sms(sms, "AD-ICICIBK-S", datetime(2026, 12, 24, 12, 0, 0))
    assert r is not None
    assert r.account_kind == "cc"
    assert r.account_last4 == "5678"
    assert r.amount == Decimal("1234.56")
    assert r.merchant == "AMAZON"
    assert r.direction == "debit"


def test_icici_credit_card_spend_amount_first():
    sms = (
        "Transaction alert: INR 1,234.56 spent on your ICICI Bank Credit "
        "Card XX5678 at AMAZON on 24-Dec-26."
    )
    r = parse_sms(sms, "AD-ICICIBK-S", datetime(2026, 12, 24, 12, 0, 0))
    assert r is not None
    assert r.account_kind == "cc"
    assert r.account_last4 == "5678"
    assert r.amount == Decimal("1234.56")


def test_icici_statement_sms_still_routes_to_statement_parser():
    sms = (
        "ICICI Bank Credit Card XX0001 Statement is sent to ch... "
        "Total of Rs 1,176.09 or minimum of Rs 100.00 is due by 23-DEC-26."
    )
    assert parse_sms(sms, "AD-ICICIBK-S", datetime(2026, 12, 23, 9, 0, 0)) is None
    s = parse_statement_sms(sms, "AD-ICICIBK-S", datetime(2026, 12, 23, 9, 0, 0))
    assert s is not None and s.total_due == Decimal("1176.09")


# ── Generic fallback for banks without a bespoke parser ──────────────────────

def test_generic_fallback_parses_sbi_debit():
    sms = (
        "Dear Customer, Your A/c XXXXX1234 has been debited with INR 500.00 on "
        "24-12-2026 to VPA swiggy@sbi. Ref 623456789012."
    )
    r = parse_sms(sms, "AD-SBIINB-S", datetime(2026, 12, 24, 13, 0, 0))
    assert r is not None
    assert r.account_last4 == "1234"
    assert r.direction == "debit"
    assert r.amount == Decimal("500.00")
    assert r.bank == "SBI"
    assert r.txn_date == date(2026, 12, 24)


def test_generic_fallback_ignores_promotional_sms():
    sms = "Get Rs 500 cashback when you spend on your SBI credit card this month. T&C apply."
    assert parse_sms(sms, "AD-SBIINB-S", datetime(2026, 12, 24, 13, 0, 0)) is None


# ── Axis payment-reminder SMS (bill, not a transaction) ──────────────────────

AXIS_PAYMENT_REMINDER_SMS = (
    "Payment of INR 3384.93 for Axis Bank Credit Card no. XX0763 is due on "
    "01-01-27 with minimum amount due of INR 100. Ignore if paid."
)


def test_axis_payment_reminder_is_not_a_transaction():
    assert parse_sms(AXIS_PAYMENT_REMINDER_SMS, "AD-AXISBK-S", datetime(2026, 12, 25, 18, 23)) is None


def test_axis_payment_reminder_parses_as_statement_summary():
    s = parse_statement_sms(
        AXIS_PAYMENT_REMINDER_SMS, "AD-AXISBK-S", datetime(2026, 12, 25, 18, 23)
    )
    assert s is not None
    assert s.total_due == Decimal("3384.93")
    assert s.min_due == Decimal("100")
    assert s.due_date == date(2027, 1, 1)
    assert s.last4 == "0763"


# ── YES BANK newer SMS shapes (no time in spend alerts, statement, payment) ──

def test_yes_bank_spend_without_time():
    sms = (
        "INR 270.00 spent on YES BANK Card X5236 @UPI AL SABA RESTAURANT "
        "13-12-2026 pm. Avl Lmt INR 457,723.00. SMS BLKCC 5236 to 9840909000 if not you"
    )
    r = parse_sms(sms, "AD-YESBNK-S", datetime(2026, 12, 13, 19, 20))
    assert r is not None
    assert r.bank == "yes"
    assert r.account_kind == "cc"
    assert r.account_last4 == "5236"
    assert r.direction == "debit"
    assert r.amount == Decimal("270.00")
    assert r.merchant == "UPI AL SABA RESTAURANT"
    assert r.txn_date == date(2026, 12, 13)


def test_yes_bank_forex_spend_without_time():
    sms = (
        "USD 10.78 spent on YES BANK Card X6109 @COMMANDCODE.AI 27-12-2026 am. "
        "Avl Lmt INR 453,433.19. SMS BLKCC 6109 to 9840909000 if not you"
    )
    r = parse_sms(sms, "AX-YESBNK-S", datetime(2026, 12, 27, 22, 55))
    assert r is not None
    assert r.bank == "yes"
    assert r.account_last4 == "6109"
    assert r.amount == Decimal("0.00")
    assert r.fx_currency == "USD"
    assert r.fx_amount == Decimal("10.78")
    assert r.merchant == "COMMANDCODE.AI"
    assert r.txn_date == date(2026, 12, 27)


YES_BANK_STATEMENT_SMS = (
    "YES BANK Credit Card XX5236 DEC-26 statement: Total due INR 3527.22 "
    "Min due INR 200.00 Due by 05-JAN-2027. Pay full outstanding including "
    "decimal value to avoid any penal charges. Pay at "
    "http://lkx.in/YESBNK/AQzxBSAW3LY View/download: "
    "http://lkx.in/YESBNK/AQzLYvc16mM Password: DOB in DDMMYYYY"
)


def test_yes_bank_statement_sms_is_bill_not_txn():
    assert parse_sms(YES_BANK_STATEMENT_SMS, "AD-YESBNK-S", datetime(2026, 12, 17, 21, 3)) is None


def test_yes_bank_statement_sms_parses_as_statement_summary():
    s = parse_statement_sms(
        YES_BANK_STATEMENT_SMS, "AD-YESBNK-S", datetime(2026, 12, 17, 21, 3)
    )
    assert s is not None
    assert s.total_due == Decimal("3527.22")
    assert s.min_due == Decimal("200.00")
    assert s.due_date == date(2027, 1, 5)
    assert s.last4 == "5236"


def test_yes_bank_payment_received_without_card_number():
    sms = (
        "An amount of INR 1345.4 received on your YES BANK Credit Card ending "
        "from UPI RF 308753002817 on 25-12-26. Current Total Amount Due is "
        "INR 2181.82 and Min Amount Due INR 200 due on 05-01-27. - YES BANK LTD"
    )
    r = parse_sms(sms, "AD-YESBNK-S", datetime(2026, 12, 25, 11, 33))
    assert r is not None
    assert r.bank == "yes"
    assert r.account_kind == "cc"
    assert r.account_last4 == ""
    assert r.direction == "credit"
    assert r.txn_type.value == "cc_payment"
    assert r.amount == Decimal("1345.4")
    assert r.txn_ref == "308753002817"
    assert r.txn_date == date(2026, 12, 25)
    assert r.cc_total_due == Decimal("2181.82")
    assert r.cc_min_due == Decimal("200")
    assert r.cc_due_date == date(2027, 1, 5)


def test_yes_bank_payment_received_with_card_number():
    sms = (
        "An amount of INR 500 received on your YES BANK Credit Card ending 6109 "
        "from UPI RF 308753002817 on 25-12-26."
    )
    r = parse_sms(sms, "AD-YESBNK-S", datetime(2026, 12, 25, 11, 33))
    assert r is not None
    assert r.account_last4 == "6109"
    assert r.amount == Decimal("500")


# ── Federal Bank OneCard (VA-FEDONE-S) additional shapes ─────────────────────

def test_onecard_old_bill_reminder_is_statement_summary():
    sms = (
        "Hi, Hope you love using your Federal One Credit Card! Your June-2026 bill "
        "of Rs.722.00 is ready. Please pay by 01 Jul, 2026 through the OneCard app. "
        "View statement: 1crd.in/OneCrd/bill"
    )
    assert parse_sms(sms, "VA-FEDONE-S", datetime(2026, 6, 14, 17, 46)) is None
    s = parse_statement_sms(sms, "VA-FEDONE-S", datetime(2026, 6, 14, 17, 46))
    assert s is not None
    assert s.total_due == Decimal("722.00")
    assert s.due_date == date(2026, 7, 1)
    assert s.last4 is None


def test_onecard_youve_paid_spend_sms():
    sms = (
        "You've paid Rs. 100.17 at Openai *chatgpt Subscr with your Federal Bank "
        "One Credit Card xxXX3290 and earned reward points. To dispute, click: "
        "https://1crd.in/OneCrd/HQL"
    )
    r = parse_sms(sms, "VA-FEDONE-S", datetime(2026, 12, 16, 3, 31))
    assert r is not None
    assert r.bank == "federal"
    assert r.account_kind == "cc"
    assert r.account_last4 == "3290"
    assert r.direction == "debit"
    assert r.amount == Decimal("100.17")
    assert r.merchant == "Openai *chatgpt Subscr"


# ── IDBI Bank savings credits (VM-IDBIBK-S) ──────────────────────────────────
# Real samples — monthly salary credits:
#   "IDBI Bank A/c NN26953 credited for INR 84800.00 through Net Banking.
#    Bal INR 84800.63 (incl. of chq in clg) as of 03 DEC 18:49 hrs."
# The account mask is NN+5 digits and the date has no year.

IDBI_SALARY_DEC_SMS = (
    "IDBI Bank A/c NN26953 credited for INR 84800.00 through Net Banking. "
    "Bal INR 84800.63 (incl. of chq in clg) as of 03 DEC 18:49 hrs."
)
_IDBI_DEC_RECV = datetime(2026, 12, 3, 18, 49, 0)

IDBI_SALARY_JAN_SMS = (
    "IDBI Bank A/c NN26953 credited for INR 84800.00 through Net Banking. "
    "Bal INR 85068.63 (incl. of chq in clg) as of 02 JAN 13:57 hrs."
)
_IDBI_JAN_RECV = datetime(2027, 1, 2, 13, 57, 0)


def test_idbi_salary_credit_amount_and_direction():
    r = parse_sms(IDBI_SALARY_DEC_SMS, "VM-IDBIBK-S", _IDBI_DEC_RECV)
    assert r is not None
    assert r.amount == Decimal("84800.00")
    assert r.direction == "credit"
    assert r.txn_type.value == "standard"  # salary credit counts as income


def test_idbi_salary_credit_account_and_bank():
    r = parse_sms(IDBI_SALARY_DEC_SMS, "VM-IDBIBK-S", _IDBI_DEC_RECV)
    assert r is not None
    assert r.account_last4 == "6953"  # trailing 4 of NN26953
    assert r.account_kind == "savings"
    assert r.bank == "idbi"
    assert r.description_raw == IDBI_SALARY_DEC_SMS


def test_idbi_salary_credit_balance_and_date():
    r = parse_sms(IDBI_SALARY_DEC_SMS, "VM-IDBIBK-S", _IDBI_DEC_RECV)
    assert r is not None
    assert r.available_balance == Decimal("84800.63")
    assert r.txn_date == date(2026, 12, 3)
    assert r.merchant is None  # "Net Banking" is a channel, not a counterparty


def test_idbi_salary_credit_january_sample():
    r = parse_sms(IDBI_SALARY_JAN_SMS, "VM-IDBIBK-S", _IDBI_JAN_RECV)
    assert r is not None
    assert r.txn_date == date(2027, 1, 2)
    assert r.available_balance == Decimal("85068.63")
    assert r.amount == Decimal("84800.00")


def test_idbi_date_year_inferred_backwards_across_new_year():
    # Received 01-JAN 00:05, alert stamped "as of 31 DEC 23:55 hrs." → prior year.
    sms = (
        "IDBI Bank A/c NN26953 credited for INR 500.00 through NEFT. "
        "Bal INR 10,000.00 as of 31 DEC 23:55 hrs."
    )
    r = parse_sms(sms, "VM-IDBIBK-S", datetime(2027, 1, 1, 0, 5, 0))
    assert r is not None
    assert r.txn_date == date(2026, 12, 31)


def test_idbi_debit_through_upi_is_not_a_merchant():
    sms = (
        "IDBI Bank A/c NN26953 debited for INR 1,200.00 through UPI. "
        "Bal INR 83,668.63 (incl. of chq in clg) as of 04 DEC 10:05 hrs."
    )
    r = parse_sms(sms, "VM-IDBIBK-S", datetime(2026, 12, 4, 10, 5, 0))
    assert r is not None
    assert r.direction == "debit"
    assert r.amount == Decimal("1200.00")
    assert r.merchant is None
    assert r.available_balance == Decimal("83668.63")


def test_idbi_non_transaction_notices_are_skipped():
    strike = (
        "Dear Customer, Some Employee Unions have called a strike on Dec 3, 2026. "
        "In case of branch closure,our digital banking channels will remain "
        "available.IDBI Bank."
    )
    downtime = (
        "Dear Customer, services will be down from 02:00AM to 04:00AM on 23 Sep 2026. "
        "We regret the inconvenience-IDBI Bank"
    )
    assert parse_sms(strike, "VM-IDBIBK-S", datetime(2026, 12, 2, 23, 58, 0)) is None
    assert parse_sms(downtime, "VM-IDBIBK-S", datetime(2026, 9, 22, 22, 0, 0)) is None


def test_generic_fallback_long_account_mask_takes_trailing_four():
    # Non-IDBI sender whose format has no bespoke parser: the generic fallback
    # must accept 5+ digit masks (NN26953) and use their trailing 4 digits.
    sms = (
        "A/c NN26953 credited for INR 500.00 through Net Banking. "
        "Bal INR 1000.00 as of 05 DEC 09:00 hrs."
    )
    r = parse_sms(sms, "VM-SBINB-S", datetime(2026, 12, 5, 9, 0, 0))
    assert r is not None
    assert r.account_last4 == "6953"
    assert r.bank == "SBI"
    assert r.direction == "credit"
    assert r.amount == Decimal("500.00")
