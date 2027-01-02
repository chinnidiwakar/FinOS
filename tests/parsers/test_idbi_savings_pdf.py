"""Unit tests for IDBI Bank Savings PDF statement parser."""

from datetime import date
from decimal import Decimal

from parsers.idbi_savings_pdf import _extract_txns_from_lines

_SAMPLE_LINES = [
    "Date             Particulars         Chq. no Withdrawals Deposits Balance",
    "01-10-2026 AT HYDERABAD-AMEERPET ,B/F             0.00      0.00 19,200.02 Cr",
    "01-10-2026 AT HYDERABAD-AMEERPET ,UPI/627444349965/CRED 4,734.94 0.00 14,465.08 Cr",
    "01-10-2026 AT HYDERABAD-AMEERPET                  0.00   84,800.00 95,791.63 Cr",
    "       ,INET/426102000001427To0426104000126953/",
    "04-10-2026 AT HYDERABAD-AMEERPET ,UPI/632356370485/CHINNI 50,000.00 0.00 45,791.63 Cr",
    "       DIWAKAR",
    "Balance as on 31-10-2026 INR 45,791.63 Cr",
]


def test_idbi_extracts_debits_credits_wrapped_narrations_and_refs():
    txns = _extract_txns_from_lines(_SAMPLE_LINES)
    assert len(txns) == 3

    assert txns[0].txn_date == date(2026, 10, 1)
    assert txns[0].amount == Decimal("-4734.94")
    assert txns[0].reference == "627444349965"
    assert txns[0].balance == Decimal("14465.08")

    assert txns[1].amount == Decimal("84800.00")
    assert "INET/426102000001427To0426104000126953/" in txns[1].description_raw

    assert txns[2].amount == Decimal("-50000.00")
    assert txns[2].description_raw.endswith("DIWAKAR")
    assert txns[2].reference == "632356370485"


def test_idbi_preserves_dr_overdraft_balance_sign():
    txns = _extract_txns_from_lines([
        "Date Particulars Chq. no Withdrawals Deposits Balance",
        "01-10-2026 ATM WITHDRAWAL 100.00 0.00 100.00 Dr",
        "Balance as on 01-10-2026 INR 100.00 Dr",
    ])
    assert len(txns) == 1
    assert txns[0].balance == Decimal("-100.00")


def test_idbi_slash_dates_and_chq_less_header_still_parse():
    txns = _extract_txns_from_lines([
        "Date Particulars Withdrawals Deposits Balance",
        "01/10/2026 UPI/627444349965/CRED 1,000.00 0.00 9,000.00 Cr",
        "Balance as on 31/10/2026 INR 9,000.00 Cr",
    ])
    assert len(txns) == 1
    assert txns[0].txn_date == date(2026, 10, 1)
    assert txns[0].amount == Decimal("-1000.00")


def test_idbi_detect_accepts_variant_statement_wording(monkeypatch):
    from pathlib import Path
    from parsers.idbi_savings_pdf import IdbiSavingsPDFParser

    class _Page:
        def extract_text(self, layout=False):
            return (
                "IDBI BANK LTD\nAccount Statement\n"
                "Date Particulars Withdrawals Deposits Balance\n"
            )

    class _Pdf:
        pages = [_Page()]

        def __enter__(self): return self
        def __exit__(self, *a): return False

    monkeypatch.setattr("parsers.idbi_savings_pdf.pdfplumber.open", lambda *a, **k: _Pdf())
    assert IdbiSavingsPDFParser.detect(Path("statement.pdf"))


def test_idbi_detect_rejects_non_idbi_statement(monkeypatch):
    from pathlib import Path
    from parsers.idbi_savings_pdf import IdbiSavingsPDFParser

    class _Page:
        def extract_text(self, layout=False):
            return "HDFC Bank Statement\nDate Particulars Withdrawals Deposits Balance\n"

    class _Pdf:
        pages = [_Page()]

        def __enter__(self): return self
        def __exit__(self, *a): return False

    monkeypatch.setattr("parsers.idbi_savings_pdf.pdfplumber.open", lambda *a, **k: _Pdf())
    assert not IdbiSavingsPDFParser.detect(Path("statement.pdf"))
