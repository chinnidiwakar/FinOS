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


def test_sbi_card_parser_scoped_to_credit_card():
    from parsers.sbi_card_pdf import SbiCardPDFParser
    from parsers.sbi_savings_pdf import SbiSavingsPDFParser

    with patch.object(SbiCardPDFParser, "detect", return_value=True):
        assert isinstance(
            find_parser(Path("sbi_cc.pdf"), holding_type="credit_card"),
            SbiCardPDFParser,
        )
        assert find_parser(Path("sbi_cc.pdf"), holding_type="savings_account") is None

    # And the savings parser must never be offered for a credit-card holding.
    with patch.object(SbiSavingsPDFParser, "detect", return_value=True):
        assert find_parser(Path("sbi_sav.pdf"), holding_type="credit_card") is None


def test_cc_parser_rejected_for_savings_holding():
    with patch.object(HdfcCCCSVParser, "detect", return_value=True):
        assert find_parser(Path("cc.csv"), holding_type="savings_account") is None
        assert isinstance(
            find_parser(Path("cc.csv"), holding_type="credit_card"),
            HdfcCCCSVParser,
        )
