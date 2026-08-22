"""Tests for the HDFC Bank credit card CSV (NeuCoins / ~|~ format) parser."""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from textwrap import dedent

import pytest

from parsers.hdfc_cc_csv import HdfcCCCSVParser, _parse_date, _parse_amount, _parse_row, _split

# ── Sample data ───────────────────────────────────────────────────────────────

_META = dedent("""\
    Name~|~TEST USER
    Payment Due Date~|~04/06/2026
    Total Amount Due~|~34,884.00
    Credit Limit~|~2,94,000.00

""")

_TXN_HEADER = "Transaction type~|~Primary / Addon Customer Name~|~DATE~|~Description~|~AMT~|~Debit /Credit~|~Base NeuCoins*\n"

_TXN_ROWS = (
    "Domestic~|~TEST USER ~|~16/04/2026 18:02:36~|~UPI-SUNIL KUMAR  ~|~1,300.00~|~~|~\n"
    "Domestic~|~TEST USER ~|~16/04/2026 18:02:35~|~BPPY CC PAYMENT REF123~|~32,227.00~|~Cr~|~\n"
    "Domestic~|~TEST USER ~|~20/04/2026 19:58:22~|~UPI-Motor Fuels  ~|~2,000.00~|~~|~\n"
)

_REWARD_SECTION = "\nReward Points Summary\nPrograms~|~Bonus Points\n"

_FULL_CSV = _META + _TXN_HEADER + _TXN_ROWS + _REWARD_SECTION

_FULL_META = dedent("""\
    Name~|~ROHAN VERMA
    Payment Due Date~|~04/06/2026
    Statement Date~|~15/05/2026
    Total Amount Due~|~34,884.00
    Minimum Amount Due~|~1,750.00
    Credit Limit~|~2,94,000.00

    Card No: 6529 26XX XXXX 3410

""")

_FULL_CSV_WITH_SUMMARY = _FULL_META + _TXN_HEADER + _TXN_ROWS + _REWARD_SECTION


def _write(tmp_path: Path, content: str) -> Path:
    f = tmp_path / "statement.csv"
    f.write_text(content)
    return f


def _parse(content: str, tmp_path: Path):
    return HdfcCCCSVParser().parse(_write(tmp_path, content))


# ── Unit tests: helpers ───────────────────────────────────────────────────────

class TestParseDate:
    def test_full_datetime(self):      assert _parse_date("16/04/2026 18:02:36") == date(2026, 4, 16)
    def test_date_only(self):          assert _parse_date("16/04/2026") == date(2026, 4, 16)
    def test_none_on_blank(self):      assert _parse_date("") is None
    def test_none_on_none(self):       assert _parse_date(None) is None


class TestParseAmount:
    def test_with_commas(self):        assert _parse_amount("1,300.00") == Decimal("1300.00")
    def test_plain(self):              assert _parse_amount("32227.00") == Decimal("32227.00")
    def test_none_on_blank(self):      assert _parse_amount("") is None


class TestSplit:
    def test_splits_on_sep(self):
        fields = _split("Domestic~|~ARUN~|~16/04/2026~|~UPI-TEST~|~100.00~|~~|~")
        assert fields == ["Domestic", "ARUN", "16/04/2026", "UPI-TEST", "100.00", "", ""]

    def test_strips_fields(self):
        fields = _split("Domestic~|~ ARUN ~|~16/04/2026~|~ UPI-TEST  ~|~ 100.00~|~~|~")
        assert fields[1] == "ARUN"
        assert fields[3] == "UPI-TEST"


class TestParseRow:
    def _fields(self, dc="", desc="UPI-TEST", amt="1,300.00", dt="16/04/2026 18:02:36"):
        return ["Domestic", "TEST USER", dt, desc, amt, dc, ""]

    def test_purchase_is_negative(self):
        txn = _parse_row(self._fields(dc=""))
        assert txn is not None
        assert txn.amount == Decimal("-1300.00")

    def test_credit_is_positive(self):
        txn = _parse_row(self._fields(dc="Cr", amt="32,227.00"))
        assert txn is not None
        assert txn.amount == Decimal("32227.00")

    def test_cr_case_insensitive(self):
        txn = _parse_row(self._fields(dc="CR"))
        assert txn is not None
        assert txn.amount > 0

    def test_none_on_bad_date(self):
        assert _parse_row(self._fields(dt="")) is None

    def test_none_on_empty_description(self):
        assert _parse_row(self._fields(desc="")) is None

    def test_date_is_date_only(self):
        txn = _parse_row(self._fields(dt="16/04/2026 18:02:36"))
        assert txn.txn_date == date(2026, 4, 16)

    def test_description_stripped(self):
        txn = _parse_row(self._fields(desc="UPI-SUNIL KUMAR  "))
        assert txn.description_raw == "UPI-SUNIL KUMAR"


# ── Parser: detect ────────────────────────────────────────────────────────────

class TestDetect:
    def test_true_for_hdfc_cc_csv(self, tmp_path):
        assert HdfcCCCSVParser.detect(_write(tmp_path, _FULL_CSV)) is True

    def test_false_for_non_csv(self, tmp_path):
        f = tmp_path / "statement.txt"
        f.write_text(_FULL_CSV)
        assert HdfcCCCSVParser.detect(f) is False

    def test_false_for_axis_csv(self, tmp_path):
        axis = "IFSC Code :- UTIB0000131\nTran Date,DR,CR,BAL\n01-04-2026,-,-,-\n"
        assert HdfcCCCSVParser.detect(_write(tmp_path, axis)) is False

    def test_false_on_exception(self, tmp_path):
        assert HdfcCCCSVParser.detect(tmp_path / "nonexistent.csv") is False


# ── Parser: parse ─────────────────────────────────────────────────────────────

class TestParse:
    def test_count(self, tmp_path):
        assert len(_parse(_FULL_CSV, tmp_path)) == 3

    def test_purchase_negative(self, tmp_path):
        txns = _parse(_FULL_CSV, tmp_path)
        sunil = next(t for t in txns if "SUNIL KUMAR" in t.description_raw)
        assert sunil.amount == Decimal("-1300.00")

    def test_payment_positive(self, tmp_path):
        txns = _parse(_FULL_CSV, tmp_path)
        pmt = next(t for t in txns if "CC PAYMENT" in t.description_raw)
        assert pmt.amount == Decimal("32227.00")

    def test_stops_at_reward_section(self, tmp_path):
        assert len(_parse(_FULL_CSV, tmp_path)) == 3

    def test_date_correct(self, tmp_path):
        txns = _parse(_FULL_CSV, tmp_path)
        assert txns[0].txn_date == date(2026, 4, 16)

    def test_no_header_returns_empty(self, tmp_path):
        assert _parse("Name~|~TEST\nSome other content\n", tmp_path) == []

    def test_blank_lines_skipped(self, tmp_path):
        content = _META + _TXN_HEADER + "\n" + _TXN_ROWS
        assert len(_parse(content, tmp_path)) == 3


# ── Parser: statement_summary / statement_balance ─────────────────────────────

class TestStatementSummary:
    def _summary(self, content, tmp_path):
        return HdfcCCCSVParser().statement_summary(_write(tmp_path, content))

    def test_full_fields(self, tmp_path):
        s = self._summary(_FULL_CSV_WITH_SUMMARY, tmp_path)
        assert s is not None
        assert s.total_due == Decimal("34884.00")
        assert s.min_due == Decimal("1750.00")
        assert s.due_date == date(2026, 6, 4)
        assert s.statement_date == date(2026, 5, 15)
        assert s.last4 == "3410"

    def test_none_without_due_date(self, tmp_path):
        content = "Total Amount Due~|~34,884.00\n" + _TXN_HEADER + _TXN_ROWS
        assert self._summary(content, tmp_path) is None

    def test_none_without_metadata(self, tmp_path):
        assert self._summary(_TXN_HEADER + _TXN_ROWS, tmp_path) is None

    def test_bank_name(self):
        assert HdfcCCCSVParser.bank_name == "HDFC Bank"


class TestStatementBalance:
    def test_delegates_to_summary(self, tmp_path):
        bal = HdfcCCCSVParser().statement_balance(_write(tmp_path, _FULL_CSV_WITH_SUMMARY))
        assert bal == (Decimal("34884.00"), date(2026, 5, 15))

    def test_falls_back_to_due_date_without_statement_date(self, tmp_path):
        # _FULL_CSV's metadata has Payment Due Date + Total Amount Due but no
        # Statement Date — statement_date is optional on StatementSummary, so
        # statement_balance should still resolve using due_date as "as of".
        bal = HdfcCCCSVParser().statement_balance(_write(tmp_path, _FULL_CSV))
        assert bal == (Decimal("34884.00"), date(2026, 6, 4))

    def test_none_without_due_date(self, tmp_path):
        content = "Total Amount Due~|~34,884.00\n" + _TXN_HEADER + _TXN_ROWS
        assert HdfcCCCSVParser().statement_balance(_write(tmp_path, content)) is None


# ── Golden-file test ──────────────────────────────────────────────────────────

_FIXTURE_CSV  = Path(__file__).parent / "fixtures" / "HDFC3410.csv"
_FIXTURE_JSON = Path(__file__).parent / "fixtures" / "HDFC3410_expected.json"


@pytest.mark.skipif(
    not _FIXTURE_CSV.exists(),
    reason="No fixture — copy data/hdfccc/HDFC3410.csv to tests/parsers/fixtures/",
)
def test_golden_file():
    txns = HdfcCCCSVParser().parse(_FIXTURE_CSV)
    assert len(txns) > 0
    if _FIXTURE_JSON.exists():
        expected = json.loads(_FIXTURE_JSON.read_text())["transactions"]
        assert len(txns) == len(expected)
        for actual, exp in zip(
            sorted(txns, key=lambda t: (t.txn_date, str(t.amount))),
            sorted(expected, key=lambda t: (t["txn_date"], t["amount"])),
        ):
            assert str(actual.txn_date) == exp["txn_date"]
            assert actual.amount == Decimal(exp["amount"])
