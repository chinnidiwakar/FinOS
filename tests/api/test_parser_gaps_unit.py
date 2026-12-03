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
