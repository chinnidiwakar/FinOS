"""Unit tests ensuring statement parsers never match an incompatible holding_type."""

from pathlib import Path
from unittest.mock import patch

from api.services.parser_registry import find_parser
from parsers.hdfc_cc_csv import HdfcCCCSVParser
from parsers.hdfc_combined_statement_pdf import HdfcCombinedStatementPDFParser
from parsers.hdfc_savings_txt import HdfcSavingsTXTParser
from parsers.hdfc_savings_text import HdfcSavingsTextParser


def test_savings_parser_rejected_for_credit_card_holding():
    with (
        patch.object(HdfcCombinedStatementPDFParser, "detect", return_value=True),
        patch.object(HdfcSavingsTXTParser, "detect", return_value=True),
    ):
        assert find_parser(Path("stmt.pdf"), holding_type="credit_card") is None
        assert isinstance(
            find_parser(Path("stmt.pdf"), holding_type="savings_account"),
            HdfcSavingsTXTParser | HdfcCombinedStatementPDFParser,
        )


def test_text_savings_parser_rejected_for_credit_card_holding():
    with patch.object(HdfcSavingsTextParser, "detect", return_value=True):
        assert find_parser(Path("stmt.txt"), holding_type="credit_card") is None
        assert isinstance(
            find_parser(Path("stmt.txt"), holding_type="savings_account"),
            HdfcSavingsTextParser,
        )


def test_cc_parser_rejected_for_savings_holding():
    with patch.object(HdfcCCCSVParser, "detect", return_value=True):
        assert find_parser(Path("cc.csv"), holding_type="savings_account") is None
        assert isinstance(
            find_parser(Path("cc.csv"), holding_type="credit_card"),
            HdfcCCCSVParser,
        )
