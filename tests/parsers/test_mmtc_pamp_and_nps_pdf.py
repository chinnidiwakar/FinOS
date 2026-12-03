"""Unit tests for MMTC-PAMP Gold/Silver invoice parser & Protean NPS statement parser."""

from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

from parsers.mmtc_pamp_pdf import parse_mmtc_pamp_invoice
from parsers.nps_statement_pdf import parse_protean_nps_pdf

_SAMPLE_GOLD_TEXT = """
Tax Invoice
MMTC-PAMP Invoice Number: S20220013385366
Invoice Date : 11-08-2021
Order: #14666691890
24K 99.99% Purity Gold (HSN Code: 71081300) 1 Rs.4752.5 Rs.4752.50
IGST 3.00% Rs.142.58
Total Invoice Value Rs.4895.08
"""

_SAMPLE_SILVER_TEXT = """
Tax Invoice
MMTC-PAMP Invoice Number: S20260009999999
Invoice Date : 03-12-2026
Order: #99887766
999.9% Purity Silver (HSN Code: 71069100) 10.5 Rs.95.00 Rs.997.50
IGST 3.00% Rs.29.93
Total Invoice Value Rs.1027.43
"""

_SAMPLE_NPS_TEXT = """
NPS TRANSACTION STATEMENT
Oct 01, 2026 To Oct 31, 2026
NPS Transaction Statement for Tier I Account
PRAN 110108808791 Registration Date 29-Mar-23
Scheme 1 NPS TRUST A/C HDFC PENSION FUND MANAGEMENT LIMITED SCHEME E - TIER I 75.00%
DIRECT
Scheme 2 NPS TRUST A/C HDFC PENSION FUND MANAGEMENT LIMITED SCHEME C - TIER I 10.00%
DIRECT
Scheme 3 NPS TRUST A/C HDFC PENSION FUND MANAGEMENT LIMITED SCHEME G - TIER I 15.00%
DIRECT
Investment Summary
Return on Investment 7.70%
(XIRR)
(A) (B) (C) D=(A-B)+C (E)
1,26,008.56 2 1,00,000.00 0.00 26,008.56 29.48
Investment Details - Scheme Wise Summary
Particulars Scheme wise Value Total Units ( U ) NAV ( N )
NPS TRUST A/C HDFC PENSION FUND MANAGEMENT LIMITED SCHEME 95,012.47 1,848.5924 51.3972
E - TIER I DIRECT
NPS TRUST A/C HDFC PENSION FUND MANAGEMENT LIMITED SCHEME 12,413.73 405.9137 30.5822
C - TIER I DIRECT
NPS TRUST A/C HDFC PENSION FUND MANAGEMENT LIMITED SCHEME 18,582.36 656.4236 28.3085
G - TIER I DIRECT
Changes made during the selected period
"""


def _mock_pdf(text: str):
    page = MagicMock()
    page.extract_text.return_value = text
    pdf = MagicMock()
    pdf.pages = [page]
    pdf.__enter__.return_value = pdf
    pdf.__exit__.return_value = False
    return pdf


def test_parse_mmtc_pamp_gold_and_silver():
    with patch("parsers.mmtc_pamp_pdf.pdfplumber.open", return_value=_mock_pdf(_SAMPLE_GOLD_TEXT)):
        inv = parse_mmtc_pamp_invoice(Path("dummy.pdf"))
    assert inv is not None
    assert inv.invoice_no == "S20220013385366"
    assert inv.order_id == "14666691890"
    assert inv.invoice_date == date(2021, 8, 11)
    assert inv.metal == "gold"
    assert inv.purity == "24K"
    assert inv.grams == Decimal("1")
    assert inv.total_invoice_value == Decimal("4895.08")

    with patch("parsers.mmtc_pamp_pdf.pdfplumber.open", return_value=_mock_pdf(_SAMPLE_SILVER_TEXT)):
        sinv = parse_mmtc_pamp_invoice(Path("dummy.pdf"))
    assert sinv is not None
    assert sinv.metal == "silver"
    assert sinv.purity == "999"
    assert sinv.grams == Decimal("10.5")
    assert sinv.total_invoice_value == Decimal("1027.43")


def test_parse_mmtc_pamp_new_invoice_format():
    text = """
    Tax Invoice original customer copy
    Invoice Number: ONSGeOYjGwOcC2Z
    Invoice Date: 24-02-2026
    Order ID: 26664990519
    MMTC-PAMP Reference No: ONSGeOYjGwOcC2Z
    Sold By MMTC-PAMP INDIA PRIVATE LIMITED
    99.99% Purity Silver(HSN Code: 71069290) 1.7272 Rs.281.04 Rs.485.42
    IGST @ 3 % Rs. 14.58
    Total Invoice Value Rs.500
    """
    with patch("parsers.mmtc_pamp_pdf.pdfplumber.open", return_value=_mock_pdf(text)):
        inv = parse_mmtc_pamp_invoice(Path("dummy.pdf"))
    assert inv is not None
    assert inv.invoice_no == "ONSGeOYjGwOcC2Z"
    assert inv.order_id == "26664990519"
    assert inv.invoice_date == date(2026, 2, 24)
    assert inv.metal == "silver"
    assert inv.purity == "999"
    assert inv.grams == Decimal("1.7272")
    assert inv.rate_per_gram == Decimal("281.04")
    assert inv.total_invoice_value == Decimal("500")


def test_parse_zarivault_v1_and_v2_invoices():
    v1_text = """
    ZARIVAULT (OPC) PRIVATE LIMITED
    Place Of Supply: TELANGANA TAX INVOICE Invoice No: OCLL1kC-R-CTLQX
    Invoice Date: 25-11-2025
    Order ID: 26259826208
    24k Gold (HSN Code: 71081300) 0.374 12980.66 4854.36
    IGST(3%) 145.64
    Invoice Total 5000
    """
    with patch("parsers.mmtc_pamp_pdf.pdfplumber.open", return_value=_mock_pdf(v1_text)):
        v1 = parse_mmtc_pamp_invoice(Path("dummy.pdf"))
    assert v1 is not None
    assert v1.invoice_no == "OCLL1kC-R-CTLQX"
    assert v1.order_id == "26259826208"
    assert v1.invoice_date == date(2025, 11, 25)
    assert v1.metal == "gold"
    assert v1.grams == Decimal("0.374")
    assert v1.total_invoice_value == Decimal("5000")

    v2_text = """
    Tax Invoice
    RRN Code Invoice number
    500073 299311793141 ZVTIwKDSnvo4GWk
    Order ID Payment Reference Number Invoice date & time
    26556653735 20260131210440000224477355889051868 31-01-2026, 09:55 PM
    Description Grams Amount per gram Total Amount
    24k Gold
    0.2944 ₹16490.28/g ₹4854.36
    (HSN Code: 71081300)
    GOLD4YOU Offer Applied ₹-40.00
    ₹4960
    Total
    ZARIVAULT (OPC) PRIVATE LIMITED
    """
    with patch("parsers.mmtc_pamp_pdf.pdfplumber.open", return_value=_mock_pdf(v2_text)):
        v2 = parse_mmtc_pamp_invoice(Path("dummy.pdf"))
    assert v2 is not None
    assert v2.invoice_no == "ZVTIwKDSnvo4GWk"
    assert v2.order_id == "26556653735"
    assert v2.invoice_date == date(2026, 1, 31)
    assert v2.metal == "gold"
    assert v2.grams == Decimal("0.2944")
    assert v2.rate_per_gram == Decimal("16490.28")
    assert v2.total_invoice_value == Decimal("4960")


def test_parse_protean_nps_statement():
    with patch("parsers.nps_statement_pdf.pdfplumber.open", return_value=_mock_pdf(_SAMPLE_NPS_TEXT)):
        stmt = parse_protean_nps_pdf(Path("dummy.pdf"))
    assert stmt is not None
    assert stmt.pran == "110108808791"
    assert stmt.tier == "Tier I"
    assert stmt.as_of_date == date(2026, 10, 31)
    assert stmt.total_value == Decimal("126008.56")
    assert stmt.total_contribution == Decimal("100000.00")
    assert stmt.xirr == 7.7
    assert len(stmt.schemes) == 3
    assert [s.asset_class for s in stmt.schemes] == ["E", "C", "G"]
    assert stmt.schemes[0].units == Decimal("1848.5924")
    assert stmt.schemes[0].nav == Decimal("51.3972")
