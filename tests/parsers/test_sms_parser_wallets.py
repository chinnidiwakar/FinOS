"""
Wallet SMS parser tests — real sample bodies captured from a live device's SMS
history (Pluxee, Amazon Pay Balance via Juspay, Airtel Wallet).
"""

from datetime import date, datetime
from decimal import Decimal

from api.models.transactions import TxnType
from parsers.sms_parser import parse_sms

_RECV = datetime(2026, 8, 11, 12, 0, 0)


# ── Pluxee meal wallet ───────────────────────────────────────────────────────

PLUXEE_CREDIT_SMS = (
    "Your Pluxee Card has been successfully credited with Rs.8800 towards  "
    "Meal Wallet on Fri Aug 07 2026 23:14:29. Your current Meal Wallet "
    "balance is Rs.14782.00."
)

PLUXEE_DEBIT_SMS = (
    "Rs. 308.00 spent from Pluxee  Meal wallet, card no.xx1440 on "
    "5-08-2026 22:44:6 at SWIGGY . Avl bal Rs.5982.00. Not you call 18002106919"
)

PLUXEE_DEBIT_NO_CARD_SMS = (
    "Rs. 140.00 spent from Pluxee  Meal wallet, card no. on 17-07-2026 "
    "13:40:20 at CSC HOME ME BANGALORE. Avl bal Rs.8184.00. Not you call 18002106919"
)


def test_pluxee_credit_amount_and_balance():
    r = parse_sms(PLUXEE_CREDIT_SMS, "JM-Pluxee-S", _RECV)
    assert r is not None
    assert r.amount == Decimal("8800")
    assert r.available_balance == Decimal("14782.00")


def test_pluxee_credit_is_standard_not_transfer():
    # Deliberate: an employer meal-wallet credit has no matching outflow
    # elsewhere in the ledger, so it must count toward income, not be
    # excluded from analytics the way a self-funded top-up would be.
    r = parse_sms(PLUXEE_CREDIT_SMS, "JM-Pluxee-S", _RECV)
    assert r.direction == "credit"
    assert r.txn_type == TxnType.standard


def test_pluxee_credit_date():
    r = parse_sms(PLUXEE_CREDIT_SMS, "JM-Pluxee-S", _RECV)
    assert r.txn_date == date(2026, 8, 7)


def test_pluxee_credit_account_kind():
    r = parse_sms(PLUXEE_CREDIT_SMS, "JM-Pluxee-S", _RECV)
    assert r.account_kind == "wallet"
    assert r.bank == "Pluxee"


def test_pluxee_debit_amount_merchant_last4():
    r = parse_sms(PLUXEE_DEBIT_SMS, "VD-Pluxee-S", _RECV)
    assert r is not None
    assert r.amount == Decimal("308.00")
    assert r.direction == "debit"
    assert r.merchant == "SWIGGY"
    assert r.account_last4 == "1440"
    assert r.available_balance == Decimal("5982.00")


def test_pluxee_debit_date():
    r = parse_sms(PLUXEE_DEBIT_SMS, "VD-Pluxee-S", _RECV)
    assert r.txn_date == date(2026, 8, 5)


def test_pluxee_debit_blank_card_number():
    r = parse_sms(PLUXEE_DEBIT_NO_CARD_SMS, "VM-Pluxee-S", _RECV)
    assert r is not None
    assert r.account_last4 == ""
    assert r.merchant == "CSC HOME ME BANGALORE"


def test_pluxee_non_transaction_sms_returns_none():
    r = parse_sms(
        "Your Pluxee Card settings have changed. To review the changes, "
        "go to the Pluxee India App.",
        "JD-Pluxee-S", _RECV,
    )
    assert r is None


def test_pluxee_sender_variants_all_match():
    for sender in ("JM-Pluxee-S", "JD-Pluxee-S", "VM-Pluxee-S", "TX-Pluxee-S", "VD-Pluxee-S", "VA-Pluxee-S"):
        assert parse_sms(PLUXEE_DEBIT_SMS, sender, _RECV) is not None


# ── Amazon Pay Balance (via Juspay) ──────────────────────────────────────────

APAY_BALANCE_SMS_1 = (
    "Payment of Rs 1252.39 using Apay Balance successful at merchant. "
    "Updated Balance: Rs641.64 - SMS by Juspay"
)

APAY_BALANCE_SMS_2 = (
    "Payment of Rs 870.07 using Apay Balance successful at merchant."
    "Updated Balance: Rs 1116.97 -Powered by Juspay"
)


def test_amazonpay_balance_amount_and_balance():
    r = parse_sms(APAY_BALANCE_SMS_1, "CP-JUSPAY", _RECV)
    assert r is not None
    assert r.amount == Decimal("1252.39")
    assert r.available_balance == Decimal("641.64")


def test_amazonpay_balance_no_date_falls_back_to_received_at():
    r = parse_sms(APAY_BALANCE_SMS_1, "CP-JUSPAY", _RECV)
    assert r.txn_date == _RECV.date()


def test_amazonpay_balance_account_kind_and_direction():
    r = parse_sms(APAY_BALANCE_SMS_1, "CP-JUSPAY", _RECV)
    assert r.account_kind == "wallet"
    assert r.account_last4 == ""
    assert r.bank == "Amazon Pay"
    assert r.direction == "debit"


def test_amazonpay_balance_alt_spacing_variant():
    r = parse_sms(APAY_BALANCE_SMS_2, "AX-JUSPAY", _RECV)
    assert r is not None
    assert r.amount == Decimal("870.07")
    assert r.available_balance == Decimal("1116.97")


def test_amazonpay_balance_updated_balance_is_wording_variant():
    # A second real wording found during backfill: "Updated Balance is RsX"
    # instead of "Updated Balance: RsX" — same info, different phrasing.
    sms = (
        "Payment of Rs 191.00 using Apay Balance successful at merchant. "
        "Updated Balance is Rs 1251.50 - SMS by Juspay"
    )
    r = parse_sms(sms, "CP-JUSPAY", _RECV)
    assert r is not None
    assert r.amount == Decimal("191.00")
    assert r.available_balance == Decimal("1251.50")


def test_amazonpay_balance_dlt_suffix_sender_variant():
    r = parse_sms(APAY_BALANCE_SMS_1, "AD-JUSPAY-S", _RECV)
    assert r is not None


# ── Airtel Wallet ────────────────────────────────────────────────────────────

AIRTEL_WALLET_SMS = (
    "You have successfully done a Airtel Postpaid bill payment for "
    "9812340001 of Rs.487.34 from Wallet 9812340001. Avl bal Rs.0.36"
)


def test_airtel_wallet_amount_and_balance():
    r = parse_sms(AIRTEL_WALLET_SMS, "AD-AIRBNK", _RECV)
    assert r is not None
    assert r.amount == Decimal("487.34")
    assert r.available_balance == Decimal("0.36")


def test_airtel_wallet_account_kind_and_direction():
    r = parse_sms(AIRTEL_WALLET_SMS, "AD-AIRBNK", _RECV)
    assert r.account_kind == "wallet"
    assert r.account_last4 == ""
    assert r.bank == "Airtel"
    assert r.direction == "debit"


def test_airtel_wallet_no_date_falls_back_to_received_at():
    r = parse_sms(AIRTEL_WALLET_SMS, "AD-AIRBNK", _RECV)
    assert r.txn_date == _RECV.date()


def test_airtel_wallet_topup_is_transfer_not_income():
    # Self-funded top-up (from the user's own bank account) — unlike Pluxee's
    # employer-funded credit, this has a matching outflow elsewhere and must
    # stay excluded from spend/income, same as any other wallet reload.
    sms = (
        "Hello! You have added Rs.487.00 in your Airtel Payments Bank wallet. "
        "Avl Bal Rs.487.70. Txn ID. 4144726652."
    )
    r = parse_sms(sms, "AD-AIRBNK", _RECV)
    assert r is not None
    assert r.amount == Decimal("487.00")
    assert r.available_balance == Decimal("487.70")
    assert r.direction == "credit"
    assert r.txn_type == TxnType.transfer


def test_airtel_wallet_generic_merchant_payment():
    sms = (
        "You have made a payment to Myntra Designs Private Ltd of Rs.3,181.00 "
        "from Wallet 9812340001 Avl Bal Rs.0.36. Tnx ID 4594686999."
    )
    r = parse_sms(sms, "AD-AIRBNK", _RECV)
    assert r is not None
    assert r.amount == Decimal("3181.00")
    assert r.merchant == "Myntra Designs Private Ltd"
    assert r.available_balance == Decimal("0.36")
    assert r.direction == "debit"


def test_airtel_wallet_future_tense_notice_returns_none():
    # "will be applied" — a conditional future notice, not a completed txn.
    sms = (
        "A maintenance charge of Rs.20 (incl. GST) will be applied on your "
        "Airtel Money Wallet as you have not used it for the last 6 months."
    )
    r = parse_sms(sms, "AD-AIRBNK", _RECV)
    assert r is None
