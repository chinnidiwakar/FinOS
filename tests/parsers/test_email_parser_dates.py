"""
_parse_date regression tests for the email parser.

The DD-MM-YY branch used to be unanchored, so an ISO date "2026-12-10" matched
its tail as "26-12-10" and produced 2010-12-26 — a silently wrong transaction
date that then broke month bucketing and reconciliation.
"""

from datetime import date, datetime

from parsers.email_parser import _parse_date

_FALLBACK = datetime(2026, 1, 1, 12, 0, 0)


def test_iso_date_parses_as_iso_not_dd_mm_yy():
    assert _parse_date("2026-12-10", _FALLBACK) == date(2026, 12, 10)


def test_iso_datetime_prefix_parses():
    assert _parse_date("2026-12-10T09:30:00", _FALLBACK) == date(2026, 12, 10)


def test_dd_mm_yy_still_parses():
    assert _parse_date("04-06-26", _FALLBACK) == date(2026, 6, 4)


def test_dd_mm_yyyy_still_parses():
    assert _parse_date("06-07-2026", _FALLBACK) == date(2026, 7, 6)


def test_named_month_still_parses():
    assert _parse_date("04 Jun, 2026", _FALLBACK) == date(2026, 6, 4)


def test_unparseable_falls_back_to_received_at():
    assert _parse_date("yesterday-ish", _FALLBACK) == _FALLBACK.date()
