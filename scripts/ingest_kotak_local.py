"""
One-off: ingest the real Kotak statement PDF using a robust regex extraction
(the registered KotakSavingsPDFParser only extracts page 1 of this 9-page
statement — a real parser bug, table detection fails past page 1 — tracked
separately). Writes via the same match_or_insert path production ingest uses,
then upserts the closing-balance snapshot and runs categorization.
"""
import asyncio
import re
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pdfplumber

from api.core.database import AsyncSessionLocal
from api.repos.holdings import upsert_holding_valuation
from api.services.categorization import run_categorization
from api.services.matcher import Candidate, match_or_insert
from parsers.reference import extract_reference_value
from parsers.sms_parser import _classify

PERSON_ID = UUID("511c34cf-4aa4-4b32-ae24-db1abf21b73f")
KOTAK_HOLDING_ID = UUID("3499efa0-deb3-44b6-93db-0fe55ff00020")
PDF_PATH = Path("/app/kotak_25-26.pdf")
OPENING_BALANCE = Decimal("5002.70")


def extract_rows():
    full_text = []
    with pdfplumber.open(PDF_PATH) as pdf:
        for p in pdf.pages:
            full_text.append(p.extract_text())
    text = "\n".join(full_text)

    lines = [
        line for line in text.split("\n")
        if not re.search(
            r"Statement Generated|Page \d+ of|^Account Statement|Savings Account Transactions"
            r"|^# Date Description|^Rohan Verma$|^Account No\.",
            line,
        )
    ]
    blob = "\n".join(lines)

    row_start = re.compile(r"^(\d+)\s(\d{2}\s\w{3}\s\d{4})\s", re.M)
    num_re = re.compile(r"[\d,]+\.\d{2}")

    matches = list(row_start.finditer(blob))
    rows = []
    for i, m in enumerate(matches):
        start = m.start()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(blob)
        block = blob[start : start + 400] if i + 1 == len(matches) else blob[start:end]
        nums = num_re.findall(block)
        if len(nums) < 2:
            continue
        bal = Decimal(nums[-1].replace(",", ""))
        amt = Decimal(nums[-2].replace(",", ""))
        desc = block[len(m.group(0)) :]
        desc = num_re.sub("", desc)
        desc = re.sub(r"\s+", " ", desc).strip()
        txn_date = datetime.strptime(m.group(2), "%d %b %Y").date()
        rows.append((txn_date, desc, amt, bal))

    prev_bal = OPENING_BALANCE
    out = []
    for txn_date, desc, amt, bal in rows:
        if round(bal - prev_bal, 2) == round(amt, 2):
            signed = amt
        elif round(prev_bal - bal, 2) == round(amt, 2):
            signed = -amt
        else:
            signed = bal - prev_bal  # fallback: trust the balance delta
        out.append((txn_date, desc, signed, bal))
        prev_bal = bal
    return out


async def main():
    rows = extract_rows()
    print(f"extracted {len(rows)} rows, final balance={rows[-1][3]}")

    inserted = skipped = 0
    async with AsyncSessionLocal() as db:
        for txn_date, desc, amount, _bal in rows:
            txn_ref = extract_reference_value(desc)
            candidate = Candidate(
                account_id=KOTAK_HOLDING_ID,
                person_id=PERSON_ID,
                txn_date=txn_date,
                amount=amount,
                description_raw=desc,
                source="manual",
                txn_type=_classify(None, desc),
                txn_ref=txn_ref,
            )
            _, status = await match_or_insert(db, candidate)
            await db.commit()
            if status in ("inserted", "merged"):
                inserted += 1
            else:
                skipped += 1

        await upsert_holding_valuation(db, KOTAK_HOLDING_ID, rows[-1][0], rows[-1][3])
        await db.commit()
        await run_categorization(db, PERSON_ID)
        await db.commit()

    print(f"inserted={inserted} skipped={skipped}")


if __name__ == "__main__":
    asyncio.run(main())
