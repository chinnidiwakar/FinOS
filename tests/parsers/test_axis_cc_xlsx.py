"""Tests for the Axis Bank credit card XLSX parser."""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from parsers.axis_cc_xlsx import AxisCCXLSXParser, _parse_date, _parse_amount, _parse_row

# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_xlsx(tmp_path: Path, rows: list[tuple]) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    for row in rows:
        ws.append(list(row))
    path = tmp_path / "statement.xlsx"
    wb.save(path)
    return path


_HEADER_ROWS = [
    (None, None, None, None, None, None),
    ("ROHAN VERMA\nAddress", None, None,
     "Axis Bank Select Credit Card Monthly Statement\nCredit Card Number: 4111XXXXXXXX1689",
     None, None),
    ("Payment Summary", None, None, None, None, None),
    ("Total Payment Due\n₹ 48,222.74", None, "Minimum Payment Due\n₹ 1,871.00",
     None, "Payment Due Date\n08 May '26", None),
    ("Selected Statement Month\nApr 2026", None, "Credit Limit\n₹ 7,25,000.00",
     None, "Opening Balance\n₹ 45,000.00", None),
    ("Transaction Summary", None, None, None, None, None),
    ("Date", "Transaction Details", None, "Amount (INR)", "Debit/Credit", None),
]

_TXN_ROWS = [
    ("03 Apr '26", "FEE COLLECTION,KOZHIKODE", None, "₹ 11,370.07", "Debit", None),
    ("01 Apr '26", "GST", None, "₹ 141.03", "Debit", None),
    ("19 Mar '26", "BBPS Payment Received - DP016078214310U2Oy6y", None, "₹ 45,000.00", "Credit", None),
    ("** End of Statement **", None, None, None, None, None),
]

_FULL_ROWS = _HEADER_ROWS + _TXN_ROWS


# ── Unit tests: helpers ───────────────────────────────────────────────────────

class TestParseDate:
    def test_dd_mon_2digit_year(self):   assert _parse_date("03 Apr '26") == date(2026, 4, 3)
    def test_dd_mon_4digit_year(self):   assert _parse_date("19 Mar 2026") == date(2026, 3, 19)
    def test_with_surrounding_spaces(self): assert _parse_date("  01 Apr '26  ") == date(2026, 4, 1)
    def test_none_on_none(self):         assert _parse_date(None) is None
    def test_none_on_garbage(self):      assert _parse_date("Transaction Summary") is None


class TestParseAmount:
    def test_strips_rupee_symbol(self):  assert _parse_amount("₹ 11,370.07") == Decimal("11370.07")
    def test_no_symbol(self):            assert _parse_amount("11370.07") == Decimal("11370.07")
    def test_indian_commas(self):        assert _parse_amount("₹ 45,000.00") == Decimal("45000.00")
    def test_none_on_none(self):         assert _parse_amount(None) is None
    def test_none_on_empty(self):        assert _parse_amount("") is None


class TestParseRow:
    def _row(self, date_="03 Apr '26", desc="SWIGGY", amt="₹ 500.00", dc="Debit"):
        return (date_, desc, None, amt, dc, None)

    def test_debit_is_negative(self):
        txn = _parse_row(self._row(dc="Debit"))
        assert txn.amount == Decimal("-500.00")

    def test_credit_is_positive(self):
        txn = _parse_row(self._row(amt="₹ 45,000.00", dc="Credit"))
        assert txn.amount == Decimal("45000.00")

    def test_none_on_bad_date(self):
        assert _parse_row(self._row(date_="** End of Statement **")) is None

    def test_none_on_empty_description(self):
        assert _parse_row(self._row(desc="")) is None

    def test_description_verbatim(self):
        txn = _parse_row(self._row(desc="CLAUDE.AI SUBSCRIPTION,ANTHROPIC.COM"))
        assert txn.description_raw == "CLAUDE.AI SUBSCRIPTION,ANTHROPIC.COM"


# ── Parser: detect ────────────────────────────────────────────────────────────

class TestDetect:
    def test_true_for_axis_cc_xlsx(self, tmp_path):
        f = _make_xlsx(tmp_path, _FULL_ROWS)
        assert AxisCCXLSXParser.detect(f) is True

    def test_false_for_non_xlsx(self, tmp_path):
        f = tmp_path / "statement.csv"
        f.write_text("date,amount\n01/04/26,100\n")
        assert AxisCCXLSXParser.detect(f) is False

    def test_false_for_non_axis_xlsx(self, tmp_path):
        f = _make_xlsx(tmp_path, [("HDFC Bank Credit Card Statement",)])
        assert AxisCCXLSXParser.detect(f) is False

    def test_false_on_exception(self, tmp_path):
        assert AxisCCXLSXParser.detect(tmp_path / "nonexistent.xlsx") is False


# ── Parser: parse ─────────────────────────────────────────────────────────────

class TestParse:
    def _parse(self, rows, tmp_path):
        return AxisCCXLSXParser().parse(_make_xlsx(tmp_path, rows))

    def test_count(self, tmp_path):
        assert len(self._parse(_FULL_ROWS, tmp_path)) == 3

    def test_debit_negative(self, tmp_path):
        txns = self._parse(_FULL_ROWS, tmp_path)
        fee = next(t for t in txns if "FEE COLLECTION" in t.description_raw)
        assert fee.amount == Decimal("-11370.07")

    def test_credit_positive(self, tmp_path):
        txns = self._parse(_FULL_ROWS, tmp_path)
        pmt = next(t for t in txns if "BBPS" in t.description_raw)
        assert pmt.amount == Decimal("45000.00")

    def test_end_marker_stops_parsing(self, tmp_path):
        rows = _FULL_ROWS + [("30 Apr '26", "EXTRA TXN", None, "₹ 100.00", "Debit", None)]
        assert len(self._parse(rows, tmp_path)) == 3  # still 3, extra row is after end marker

    def test_no_header_returns_empty(self, tmp_path):
        rows = [("Summary", None, None, None, None, None)]
        assert self._parse(rows, tmp_path) == []

    def test_date_parsed_correctly(self, tmp_path):
        txns = self._parse(_FULL_ROWS, tmp_path)
        assert txns[0].txn_date == date(2026, 4, 3)


# ── Parser: statement_summary / statement_balance ─────────────────────────────

class TestStatementSummary:
    def _summary(self, rows, tmp_path):
        return AxisCCXLSXParser().statement_summary(_make_xlsx(tmp_path, rows))

    def test_full_fields(self, tmp_path):
        s = self._summary(_FULL_ROWS, tmp_path)
        assert s is not None
        assert s.total_due == Decimal("48222.74")
        assert s.min_due == Decimal("1871.00")
        assert s.due_date == date(2026, 5, 8)
        assert s.statement_date == date(2026, 4, 30)
        assert s.statement_period == "Apr 2026"
        assert s.last4 == "1689"

    def test_none_without_due_date(self, tmp_path):
        rows = [row for row in _HEADER_ROWS if "Payment Due Date" not in " ".join(str(c) for c in row if c)]
        assert self._summary(rows, tmp_path) is None

    def test_none_without_header(self, tmp_path):
        assert self._summary([("Summary", None, None, None, None, None)], tmp_path) is None

    def test_bank_name(self):
        assert AxisCCXLSXParser.bank_name == "Axis Bank"


class TestStatementBalance:
    def test_delegates_to_summary(self, tmp_path):
        bal = AxisCCXLSXParser().statement_balance(_make_xlsx(tmp_path, _FULL_ROWS))
        assert bal == (Decimal("48222.74"), date(2026, 4, 30))


# ── Golden-file test ──────────────────────────────────────────────────────────

_FIXTURE_DIR = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize("stem", ["ARUN1689", "ARUN5110", "ARUN5184"])
def test_golden_file(stem):
    xlsx = _FIXTURE_DIR / f"{stem}.xlsx"
    expected_json = _FIXTURE_DIR / f"{stem}_expected.json"
    if not xlsx.exists():
        pytest.skip(f"No fixture XLSX — copy data/axiscc/{stem}.xlsx to tests/parsers/fixtures/")

    txns = AxisCCXLSXParser().parse(xlsx)
    assert len(txns) > 0

    if expected_json.exists():
        expected = json.loads(expected_json.read_text())["transactions"]
        assert len(txns) == len(expected)
        for actual, exp in zip(
            sorted(txns, key=lambda t: (t.txn_date, str(t.amount))),
            sorted(expected, key=lambda t: (t["txn_date"], t["amount"])),
        ):
            assert str(actual.txn_date) == exp["txn_date"]
            assert actual.amount == Decimal(exp["amount"])
