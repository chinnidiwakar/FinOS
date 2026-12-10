"""Unit tests for parser_gaps classification and unsupported-sender ordering."""

from datetime import datetime, timezone

from api.schemas.ingest import UnsupportedSender
from api.services.parser_gaps import annotate


def test_rupee_symbol_detected_as_txn_signal():
    ann = annotate(
        channel="email",
        sender="alerts@somebank.in",
        count=3,
        sample_subject="Transaction alert",
        sample_raw_body="₹1,250.00 debited from A/c XX1234",
    )
    assert ann.parser_candidate is True
    assert ann.classification == "unrouted"
    assert ann.txn_signal is not None
    assert "₹1,250.00" in ann.txn_signal


def test_unsupported_sender_sort_puts_candidates_first():
    t1 = datetime(2026, 12, 3, 7, 44, tzinfo=timezone.utc)
    t2 = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)
    noise = UnsupportedSender(
        channel="email",
        sender="alerts@hdfcbank.bank.in",
        count=1,
        last_seen=t1,
        parser_candidate=False,
        classification="noise",
    )
    candidate = UnsupportedSender(
        channel="email",
        sender="alerts@newbank.in",
        count=5,
        last_seen=t2,
        parser_candidate=True,
        classification="unrouted",
        txn_signal="Rs.500",
    )
    rows = [noise, candidate]
    rows.sort(key=lambda x: (x.parser_candidate, x.last_seen), reverse=True)
    assert rows[0].sender == "alerts@newbank.in"
    assert rows[1].sender == "alerts@hdfcbank.bank.in"


def test_balance_only_alerts_classified_as_noise():
    email_ann = annotate(
        channel="email",
        sender="HDFC Bank InstaAlerts <alerts@hdfcbank.bank.in>",
        count=9,
        sample_subject="View: Account update for your HDFC Bank A/c",
        sample_raw_body="Available balance in your account ending XX6816 is Rs. INR 21,119.56 as on 09-DEC-26.",
    )
    assert email_ann.parser_candidate is False
    assert email_ann.classification == "noise"

    sms_ann = annotate(
        channel="sms",
        sender="JD-HDFCBK-S",
        count=3,
        sample_subject=None,
        sample_raw_body="Available Bal in HDFC Bank A/c XX6816 as on yesterday:05-DEC-26 is INR 21,119.56.",
    )
    assert sms_ann.parser_candidate is False
    assert sms_ann.classification == "noise"


def test_estatement_sender_not_flagged_as_parser_drift():
    ann = annotate(
        channel="email",
        sender="estatement@yes.bank.in",
        count=55,
        sample_subject="Your Yes_BANK_UNI Credit Card E-Statement",
        sample_raw_body="Rs.103.84 credit",
    )
    assert ann.parser_candidate is False
    assert ann.classification == "noise"
