"""
Tests for the Axis Bank savings account parser.

Golden-file tests (test_golden_file) require a real anonymized PDF at:
  tests/parsers/fixtures/axis_savings_sample.pdf
  tests/parsers/fixtures/axis_savings_expected.json

All other tests use mocked pdfplumber output and run without any fixtures.
"""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from parsers.axis_savings import AxisSavingsParser, _parse_amount, _parse_date, _find_header

# ── Helpers ───────────────────────────────────────────────────────────────────

HEADER_ROW = ["Tran Date", "Chq./Ref.No.", "Particulars", "Debit", "Credit", "Balance"]

SAMPLE_ROWS = [
    HEADER_ROW,
    ["01-Jan-2024", "NEFT001",   "SALARY CREDIT - EMPLOYER XYZ",  "",           "1,00,000.00", "1,50,000.00"],
    ["05-Jan-2024", "UPI002",    "UPI/SWIGGY INDIA/ORDER123",      "450.00",     "",            "1,49,550.00"],
    ["10-Jan-2024", "IMPS003",   "IMPS/TRANSFER/TO FRIEND",        "5,000.00",   "",            "1,44,550.00"],
    ["15-Jan-2024", "REF004",    "REFUND/AMAZON/ORD456",           "",           "750.00",      "1,45,300.00"],
]

AXIS_PAGE_TEXT = "IFSC Code :UTIB0000131\nStatement of Axis Account No :XXXXXXXXXX\nTran Date Chq No Particulars Debit Credit Balance"


def _make_pdf_mock(pages_text: list[str], pages_tables: list[list]) -> MagicMock:
    """Return a mock that works as `with pdfplumber.open(...) as pdf:`."""
    pages = []
    for text, table in zip(pages_text, pages_tables):
        page = MagicMock()
        page.extract_text.return_value = text
        page.extract_table.return_value = table
        pages.append(page)
    mock_pdf = MagicMock()
    mock_pdf.pages = pages
    mock_pdf.__enter__ = MagicMock(return_value=mock_pdf)
    mock_pdf.__exit__ = MagicMock(return_value=False)
    return mock_pdf


def _parse(table: list[list], page_text: str = AXIS_PAGE_TEXT):
    fake = _make_pdf_mock([page_text], [table])
    with patch("parsers.axis_savings.pdfplumber.open", return_value=fake):
        return AxisSavingsParser().parse(Path("dummy.pdf"))


# ── Unit tests: helper functions ──────────────────────────────────────────────

class TestParseDate:
    def test_dd_mmm_yyyy(self):      assert _parse_date("01-Jan-2024") == date(2024, 1, 1)
    def test_dd_mm_yyyy(self):       assert _parse_date("01-01-2024") == date(2024, 1, 1)
    def test_dd_slash_mm_yyyy(self): assert _parse_date("01/01/2024") == date(2024, 1, 1)
    def test_none_on_blank(self):    assert _parse_date(None) is None
    def test_none_on_garbage(self):  assert _parse_date("Opening Balance") is None


class TestParseAmount:
    def test_plain(self):                    assert _parse_amount("1234.56") == Decimal("1234.56")
    def test_indian_commas(self):            assert _parse_amount("1,23,456.78") == Decimal("123456.78")
    def test_lakhs(self):                    assert _parse_amount("1,00,000.00") == Decimal("100000.00")
    def test_crores(self):                   assert _parse_amount("1,23,45,678.90") == Decimal("12345678.90")
    def test_none_on_blank(self):            assert _parse_amount("") is None
    def test_none_on_none(self):             assert _parse_amount(None) is None
    def test_none_on_text(self):             assert _parse_amount("N/A") is None


class TestFindHeader:
    def test_finds_standard_header(self):
        idx, cm = _find_header(SAMPLE_ROWS)
        assert idx == 0
        assert "date" in cm and "desc" in cm and "debit" in cm and "credit" in cm

    def test_returns_none_for_no_header(self):
        idx, cm = _find_header([["Foo", "Bar", "Baz"]])
        assert idx is None


# ── Parser: detect ────────────────────────────────────────────────────────────

class TestDetect:
    def test_true_for_axis_savings(self, tmp_path):
        fake = _make_pdf_mock([AXIS_PAGE_TEXT], [SAMPLE_ROWS])
        with patch("parsers.axis_savings.pdfplumber.open", return_value=fake):
            assert AxisSavingsParser.detect(tmp_path / "x.pdf") is True

    def test_false_for_hdfc(self, tmp_path):
        # HDFC IFSC starts with HDFC, not UTIB
        fake = _make_pdf_mock(["IFSC Code :HDFC0001234\nTran Date Debit Credit Balance"], [[]])
        with patch("parsers.axis_savings.pdfplumber.open", return_value=fake):
            assert AxisSavingsParser.detect(tmp_path / "x.pdf") is False

    def test_false_for_non_pdf_extension(self, tmp_path):
        # detect() returns False immediately for non-.pdf files, no pdfplumber call
        assert AxisSavingsParser.detect(tmp_path / "statement.csv") is False

    def test_false_when_no_tran_date_header(self, tmp_path):
        # Has UTIB but no transaction table marker
        fake = _make_pdf_mock(["IFSC Code :UTIB0000131\nSome other content"], [[]])
        with patch("parsers.axis_savings.pdfplumber.open", return_value=fake):
            assert AxisSavingsParser.detect(tmp_path / "x.pdf") is False

    def test_false_on_exception(self, tmp_path):
        with patch("parsers.axis_savings.pdfplumber.open", side_effect=Exception("bad pdf")):
            assert AxisSavingsParser.detect(tmp_path / "x.pdf") is False


# ── Parser: parse ─────────────────────────────────────────────────────────────

class TestParse:
    def test_transaction_count(self):
        assert len(_parse(SAMPLE_ROWS)) == 4

    def test_credit_is_positive(self):
        txns = _parse(SAMPLE_ROWS)
        salary = next(t for t in txns if "SALARY" in t.description_raw)
        assert salary.amount == Decimal("100000.00")

    def test_debit_is_negative(self):
        txns = _parse(SAMPLE_ROWS)
        swiggy = next(t for t in txns if "SWIGGY" in t.description_raw)
        assert swiggy.amount == Decimal("-450.00")

    def test_description_is_verbatim(self):
        txns = _parse(SAMPLE_ROWS)
        swiggy = next(t for t in txns if "SWIGGY" in t.description_raw)
        assert swiggy.description_raw == "UPI/SWIGGY INDIA/ORDER123"

    def test_date_parsed_correctly(self):
        txns = _parse(SAMPLE_ROWS)
        assert txns[0].txn_date == date(2024, 1, 1)

    def test_balance_parsed(self):
        txns = _parse(SAMPLE_ROWS)
        assert txns[0].balance == Decimal("150000.00")

    def test_reference_parsed(self):
        txns = _parse(SAMPLE_ROWS)
        assert txns[0].reference == "NEFT001"

    def test_indian_lakh_amount(self):
        rows = [HEADER_ROW, ["01-Jan-2024", "R1", "CREDIT", "", "12,34,567.89", "12,34,567.89"]]
        txns = _parse(rows)
        assert txns[0].amount == Decimal("1234567.89")

    def test_skips_rows_without_date(self):
        rows = [
            HEADER_ROW,
            ["", "", "Opening Balance", "", "50,000.00", "50,000.00"],
            ["01-Jan-2024", "R1", "SALARY", "", "1,00,000.00", "1,50,000.00"],
        ]
        assert len(_parse(rows)) == 1

    def test_skips_rows_with_no_amount(self):
        rows = [HEADER_ROW, ["01-Jan-2024", "R1", "NO AMOUNT ROW", "", "", ""]]
        assert len(_parse(rows)) == 0

    def test_multi_page_with_header(self):
        page2 = [HEADER_ROW, ["16-Jan-2024", "R5", "GROCERY", "2,000.00", "", "1,43,300.00"]]
        fake = _make_pdf_mock(
            [AXIS_PAGE_TEXT, AXIS_PAGE_TEXT],
            [SAMPLE_ROWS, page2],
        )
        with patch("parsers.axis_savings.pdfplumber.open", return_value=fake):
            txns = AxisSavingsParser().parse(Path("dummy.pdf"))
        assert len(txns) == 5

    def test_multi_page_headerless_continuation(self):
        """Real Axis PDFs: header on page 1 only, pages 2+ are pure data rows."""
        page2_no_header = [
            ["16-Jan-2024", "", "GROCERY STORE", "2,000.00", "", "1,43,300.00", "131"],
            ["17-Jan-2024", "", "SALARY CREDIT", "", "50,000.00", "1,93,300.00", "131"],
        ]
        fake = _make_pdf_mock(
            [AXIS_PAGE_TEXT, AXIS_PAGE_TEXT],
            [SAMPLE_ROWS, page2_no_header],
        )
        with patch("parsers.axis_savings.pdfplumber.open", return_value=fake):
            txns = AxisSavingsParser().parse(Path("dummy.pdf"))
        assert len(txns) == 6  # 4 from page1 + 2 from headerless page2

    def test_empty_page_skipped(self):
        fake = _make_pdf_mock([AXIS_PAGE_TEXT, AXIS_PAGE_TEXT], [SAMPLE_ROWS, None])
        with patch("parsers.axis_savings.pdfplumber.open", return_value=fake):
            txns = AxisSavingsParser().parse(Path("dummy.pdf"))
        assert len(txns) == 4


# ── Golden-file test (requires real fixture PDF) ──────────────────────────────

_FIXTURE_PDF = Path(__file__).parent / "fixtures" / "axis_savings_sample.pdf"
_FIXTURE_JSON = Path(__file__).parent / "fixtures" / "axis_savings_expected.json"


@pytest.mark.skipif(
    not _FIXTURE_PDF.exists(),
    reason="No fixture PDF — add anonymized statement to tests/parsers/fixtures/",
)
def test_golden_file():
    txns = AxisSavingsParser().parse(_FIXTURE_PDF)
    expected = json.loads(_FIXTURE_JSON.read_text())["transactions"]

    assert len(txns) == len(expected), f"Expected {len(expected)} txns, got {len(txns)}"
    for actual, exp in zip(
        sorted(txns, key=lambda t: (t.txn_date, t.amount)),
        sorted(expected, key=lambda t: (t["txn_date"], t["amount"])),
    ):
        assert str(actual.txn_date) == exp["txn_date"]
        assert actual.amount == Decimal(exp["amount"])
        assert actual.description_raw == exp["description_raw"]
