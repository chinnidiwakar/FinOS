#!/usr/bin/env python3
"""
Generate a golden-file expected JSON from a real bank statement.

Usage:
    python scripts/generate_fixture.py path/to/statement.csv
    python scripts/generate_fixture.py path/to/statement.pdf

Output: tests/parsers/fixtures/<stem>_expected.json

Review the output JSON before committing — it contains financial data.
Raw statement files (.csv / .pdf) are gitignored; the expected JSON is your call.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from parsers.axis_cc_xlsx import AxisCCXLSXParser
from parsers.axis_savings import AxisSavingsParser
from parsers.axis_savings_csv import AxisSavingsCSVParser
from parsers.base import BaseParser
from parsers.hdfc_cc_csv import HdfcCCCSVParser
from parsers.hdfc_savings_txt import HdfcSavingsTXTParser
from parsers.hdfc_savings_text import HdfcSavingsTextParser
from parsers.sbi_card_pdf import SbiCardPDFParser

_PARSERS: list[type[BaseParser]] = [
    AxisSavingsParser,
    AxisSavingsCSVParser,
    HdfcSavingsTXTParser,
    HdfcSavingsTextParser,
    AxisCCXLSXParser,
    HdfcCCCSVParser,
    SbiCardPDFParser,
]


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit("Usage: python scripts/generate_fixture.py <path/to/statement>")

    src = Path(sys.argv[1])
    if not src.exists():
        sys.exit(f"File not found: {src}")

    parser = next((cls() for cls in _PARSERS if cls.detect(src)), None)
    if parser is None:
        sys.exit(f"No parser matched {src.name}. Registered: {[c.__name__ for c in _PARSERS]}")

    print(f"Parsing with {type(parser).__name__} ...")
    txns = parser.parse(src)
    if not txns:
        sys.exit("Parser returned 0 transactions — check the file format")

    print(f"Parsed {len(txns)} transactions")

    out_path = Path("tests/parsers/fixtures") / f"{src.stem}_expected.json"
    payload = {
        "source": src.name,
        "parser": type(parser).__name__,
        "transaction_count": len(txns),
        "transactions": [
            {
                "txn_date": str(t.txn_date),
                "amount": str(t.amount),
                "description_raw": t.description_raw,
                "balance": str(t.balance) if t.balance is not None else None,
                "reference": t.reference,
            }
            for t in sorted(txns, key=lambda t: (t.txn_date, str(t.amount)))
        ],
    }

    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
    print(f"Written to {out_path}")
    print()
    print("Next steps:")
    print(f"  1. Review {out_path} — contains financial data, anonymize if committing")
    print(f"  2. Copy the statement to tests/parsers/fixtures/{src.stem}{src.suffix}")
    print("  3. Run: pytest tests/parsers/ -v")


if __name__ == "__main__":
    main()
