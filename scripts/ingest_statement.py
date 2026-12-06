#!/usr/bin/env python3
"""
Manually push a bank statement PDF into the ingestion queue.

Usage:
    python scripts/ingest_statement.py \\
        --holding-id <uuid> \\
        --person-id  <uuid> \\
        path/to/statement.pdf

The script:
  1. Detects which parser handles the file
  2. Parses the PDF locally
  3. Pushes the batch to Redis (finos:parsed_txns)
  4. The ingestion service running in the API container picks it up within 30s

Requires: REDIS_URL env var (set automatically when using 'mise exec')
"""

import argparse
import json
import os
import sys
from pathlib import Path
from uuid import UUID

# Allow running from project root without installing as a package
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import redis

from parsers.axis_cc_pdf import AxisCCPDFParser
from parsers.axis_cc_xlsx import AxisCCXLSXParser
from parsers.axis_relationship_statement_pdf import AxisRelationshipStatementPDFParser
from parsers.axis_savings import AxisSavingsParser
from parsers.axis_savings_csv import AxisSavingsCSVParser
from parsers.base import BaseParser, ParsedTxn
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

_PARSERS: list[type[BaseParser]] = [
    IciciCCPDFParser,
    AxisCCPDFParser,
    HdfcCCPDFParser,
    SbiCardPDFParser,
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

QUEUE_KEY = "finos:parsed_txns"


def find_parser(file: Path, password: str | None = None) -> BaseParser | None:
    for cls in _PARSERS:
        try:
            if cls.detect(file, password=password):
                return cls(password=password)
        except Exception:
            pass
    return None


def push_to_queue(r: redis.Redis, holding_id: UUID, person_id: UUID, source_file: str, txns: list[ParsedTxn]) -> None:
    payload = {
        "holding_id": str(holding_id),
        "person_id": str(person_id),
        "source_file": source_file,
        "transactions": [
            {
                "txn_date": str(t.txn_date),
                "amount": str(t.amount),
                "description_raw": t.description_raw,
                "balance": str(t.balance) if t.balance is not None else None,
                "reference": t.reference,
            }
            for t in txns
        ],
    }
    r.rpush(QUEUE_KEY, json.dumps(payload))


def main() -> None:
    parser = argparse.ArgumentParser(description="Push a bank statement PDF into the ingestion queue")
    parser.add_argument("file", type=Path, help="Path to the PDF statement")
    parser.add_argument("--holding-id", required=True, type=UUID, help="UUID of the holding (account) in FinOS DB")
    parser.add_argument("--person-id",  required=True, type=UUID, help="UUID of the person in FinOS DB")
    parser.add_argument("--password", default=None, help="PDF password (for CC statements)")
    parser.add_argument("--redis-url", default=os.environ.get("REDIS_URL", "redis://localhost:6379/0"))
    args = parser.parse_args()

    if not args.file.exists():
        sys.exit(f"File not found: {args.file}")

    print(f"Detecting parser for {args.file.name} ...")
    bank_parser = find_parser(args.file, password=args.password)
    if bank_parser is None:
        sys.exit(f"No parser matched {args.file.name}. Registered parsers: {[c.__name__ for c in _PARSERS]}")

    print(f"Using parser: {type(bank_parser).__name__}")
    print("Parsing PDF ...")
    txns = bank_parser.parse(args.file)
    if not txns:
        sys.exit("Parser returned 0 transactions — check the PDF format")

    for t in txns[:5]:
        sign = "+" if t.amount >= 0 else ""
        print(f"  {t.txn_date}  {sign}{t.amount:>12}  {t.description_raw[:60]}")
    if len(txns) > 5:
        print(f"  ... ({len(txns) - 5} more)")

    summary = bank_parser.statement_summary(args.file)
    if summary:
        print("\nStatement summary:")
        print(f"  Total due:  {summary.total_due}")
        print(f"  Min due:    {summary.min_due}")
        print(f"  Due date:   {summary.due_date}")
        print(f"  Period:     {summary.statement_period}")
        if summary.last4:
            print(f"  Last 4:     {summary.last4}")

    print(f"\nParsed {len(txns)} transactions. Pushing to Redis queue ...")
    r = redis.from_url(args.redis_url)
    push_to_queue(r, args.holding_id, args.person_id, args.file.name, txns)

    print(f"Done. Queue depth: {r.llen(QUEUE_KEY)}")
    print("The ingestion service will pick this up within 30 seconds.")


if __name__ == "__main__":
    main()
