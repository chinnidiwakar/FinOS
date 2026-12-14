from pathlib import Path

from parsers.axis_cc_pdf import AxisCCPDFParser
from parsers.axis_cc_xlsx import AxisCCXLSXParser
from parsers.axis_relationship_statement_pdf import AxisRelationshipStatementPDFParser
from parsers.axis_savings import AxisSavingsParser
from parsers.axis_savings_csv import AxisSavingsCSVParser
from parsers.base import BaseParser
from parsers.federal_onecard_pdf import FederalOneCardPDFParser
from parsers.hdfc_cc_csv import HdfcCCCSVParser
from parsers.hdfc_cc_pdf import HdfcCCPDFParser
from parsers.hdfc_combined_statement_pdf import HdfcCombinedStatementPDFParser
from parsers.hdfc_savings_txt import HdfcSavingsTXTParser
from parsers.hdfc_savings_text import HdfcSavingsTextParser
from parsers.icici_cc_pdf import IciciCCPDFParser
from parsers.idbi_savings_pdf import IdbiSavingsPDFParser
from parsers.kotak_savings_pdf import KotakSavingsPDFParser
from parsers.sbi_card_pdf import SbiCardPDFParser
from parsers.sbi_savings_pdf import SbiSavingsPDFParser
from parsers.uco_savings_pdf import UcoBankSavingsPDFParser
from parsers.yes_bank_card_pdf import YesBankCardPDFParser

PARSERS: list[type[BaseParser]] = [
    IciciCCPDFParser,
    AxisCCPDFParser,
    HdfcCCPDFParser,
    SbiCardPDFParser,
    YesBankCardPDFParser,
    FederalOneCardPDFParser,
    AxisSavingsParser,
    AxisSavingsCSVParser,
    HdfcSavingsTXTParser,
    HdfcSavingsTextParser,
    AxisCCXLSXParser,
    HdfcCCCSVParser,
    SbiSavingsPDFParser,
    UcoBankSavingsPDFParser,
    KotakSavingsPDFParser,
    IdbiSavingsPDFParser,
    HdfcCombinedStatementPDFParser,
    AxisRelationshipStatementPDFParser,
]


def find_parser(
    file_path: Path,
    password: str | None = None,
    holding_type: str | None = None,
) -> BaseParser | None:
    for cls in PARSERS:
        if holding_type and cls.account_type and cls.account_type != holding_type:
            continue
        try:
            if cls.detect(file_path, password=password):
                return cls(password=password)
        except Exception:
            pass
    return None
