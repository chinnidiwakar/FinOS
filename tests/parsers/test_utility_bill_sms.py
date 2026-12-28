"""APEPDCL (Eastern Power) app-notification bill text parser tests."""

from datetime import date
from decimal import Decimal

from parsers.sms_parser import parse_utility_bill_sms

SAMPLE_BILL_1 = (
    "Electricity Bill for SCNO:112419M025096668 is Generated\n"
    "Dear Consumer, Your Electricity bill for Service Number:112419M025096668 "
    "for this month(DEC-2026) has been generated. Total due amount Rs.267/-. "
    "Please pay by the due date(23-12-2026) to avoid late fees. Date:10-DEC-2026"
)

SAMPLE_BILL_2 = (
    "Electricity Bill for SCNO:112419M025370593 is Generated\n"
    "Dear Consumer, Your Electricity bill for Service Number:112419M025370593 "
    "for this month(DEC-2026) has been generated. Total due amount Rs.78/-. "
    "Please pay by the due date(23-12-2026) to avoid late fees. Date:10-DEC-2026"
)


def test_apepdcl_notification_parses_account_amount_due_and_period():
    r = parse_utility_bill_sms(SAMPLE_BILL_1, "APEPDCL")
    assert r is not None
    assert r.biller == "APEPDCL"
    assert r.category == "electricity"
    assert r.account_ref == "112419M025096668"
    assert r.amount == Decimal("267")
    assert r.due_date == date(2026, 12, 23)
    assert r.period == "DEC-2026"


def test_apepdcl_second_scno_parses():
    r = parse_utility_bill_sms(SAMPLE_BILL_2)
    assert r is not None
    assert r.account_ref == "112419M025370593"
    assert r.amount == Decimal("78")
    assert r.due_date == date(2026, 12, 23)


def test_utility_bill_requires_account_amount_and_due_date():
    assert parse_utility_bill_sms("Electricity bill generated. Total due amount Rs.267/-", "APEPDCL") is None
    assert parse_utility_bill_sms(
        "Electricity bill for SCNO:112419M025096668. Please pay by due date(23-12-2026)",
        "APEPDCL",
    ) is None
    assert parse_utility_bill_sms(
        "Electricity bill for SCNO:112419M025096668. Total due amount Rs.267/-",
        "APEPDCL",
    ) is None


def test_unrelated_notification_is_ignored():
    assert parse_utility_bill_sms("Your order has been delivered. Tap to view.", "APEPDCL") is None
    assert parse_utility_bill_sms("Electricity Bill for SCNO:112419M025096668 is Generated", "APEPDCL") is None
