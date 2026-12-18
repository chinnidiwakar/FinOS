"""
Parser worker — runs in the isolated parser container (no DB access).

Watches /input for PDFs. Each PDF must have a sidecar .meta.json:
  { "holding_id": "<uuid>", "person_id": "<uuid>" }

On successful parse, pushes a JSON message to the Redis queue
  finos:parsed_txns
then moves the PDF + sidecar to /output/<holding_id>/ for archival.
"""

import json
import logging
import os
import shutil
import time
from pathlib import Path

import redis as redis_lib

from parsers.axis_cc_pdf import AxisCCPDFParser
from parsers.axis_cc_xlsx import AxisCCXLSXParser
from parsers.axis_relationship_statement_pdf import AxisRelationshipStatementPDFParser
from parsers.axis_savings import AxisSavingsParser
from parsers.axis_savings_csv import AxisSavingsCSVParser
from parsers.base import BaseParser, ParsedTxn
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

logger = logging.getLogger(__name__)

INPUT_DIR = Path("/input")
OUTPUT_DIR = Path("/output")
QUEUE_KEY = "finos:parsed_txns"

# Registered parsers in detection priority order.
# CC PDF parsers need a password — they detect() without one (returns False for
# password-protected files), so they won't match in the worker's no-password path.
# They are registered here for completeness; the email attachment path
# (ingest_statement_bytes via api/services) handles passwords correctly.
_PARSERS: list[type[BaseParser]] = [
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


def _find_parser(file: Path) -> BaseParser | None:
    for cls in _PARSERS:
        try:
            if cls.detect(file):
                return cls()
        except Exception:
            logger.exception("Parser %s raised during detect(%s)", cls.__name__, file.name)
    return None


def _push_to_queue(r: redis_lib.Redis, holding_id: str, person_id: str, source_file: str, txns: list[ParsedTxn]) -> None:
    payload = {
        "holding_id": holding_id,
        "person_id": person_id,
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
    logger.info("Pushed %d transactions to queue (holding=%s file=%s)", len(txns), holding_id, source_file)


def _archive(pdf: Path, meta: Path, holding_id: str) -> None:
    import uuid
    safe_holding_id = str(uuid.UUID(holding_id))
    dest = (OUTPUT_DIR / safe_holding_id).resolve()
    if not dest.is_relative_to(OUTPUT_DIR.resolve()):
        raise ValueError(f"Invalid holding_id for archive: {holding_id!r}")
    dest.mkdir(parents=True, exist_ok=True)
    shutil.move(str(pdf), dest / pdf.name)
    shutil.move(str(meta), dest / meta.name)


def process_file(r: redis_lib.Redis, pdf: Path) -> None:
    meta_path = pdf.with_suffix(".meta.json")
    if not meta_path.exists():
        logger.warning("No sidecar found for %s — skipping (create %s)", pdf.name, meta_path.name)
        return

    try:
        meta = json.loads(meta_path.read_text())
        holding_id = meta["holding_id"]
        person_id = meta["person_id"]
    except (json.JSONDecodeError, KeyError) as exc:
        logger.error("Bad sidecar %s: %s", meta_path.name, exc)
        return

    parser = _find_parser(pdf)
    if parser is None:
        logger.warning("No parser matched %s", pdf.name)
        return

    try:
        txns = parser.parse(pdf)
    except Exception:
        logger.exception("Parser failed on %s", pdf.name)
        return

    if not txns:
        logger.warning("Parser returned 0 transactions for %s", pdf.name)
        return

    _push_to_queue(r, holding_id, person_id, pdf.name, txns)
    _archive(pdf, meta_path, holding_id)


def main() -> None:
    r = redis_lib.from_url(os.environ["REDIS_URL"])
    logger.info("Parser worker started — watching %s", INPUT_DIR)
    INPUT_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    while True:
        for ext in ("*.pdf", "*.csv", "*.txt", "*.xlsx"):
            for file in sorted(INPUT_DIR.glob(ext)):
                process_file(r, file)
        time.sleep(5)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    main()
