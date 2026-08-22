"""
HDFC PPF statement sync — upserts a `ppf` holding's balance history from a
parsed bank statement PDF (parsers/hdfc_ppf_pdf.py).

Not a transaction-ledger sync (a PPF deposit is normally already recorded as
a transfer/investment outflow on the source savings account) — this only
writes holding_valuations, one per statement row's Closing Balance, mirroring
sync/cams_sync.py's "holdings snapshot" approach. A multi-row statement
backfills the holding's balance history across all the dates it covers.

Dedup / matching: by `metadata.account_number` (PPF account number). Creates
a new `ppf` holding if none matches — same create-or-update pattern as CAMS.
"""

import uuid
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.holdings import Holding
from api.repos.holdings import upsert_holding_valuation
from parsers.hdfc_ppf_pdf import ParsedPPFRow


async def _find_ppf_holding(
    session: AsyncSession, person_id: UUID, account_no: str
) -> Holding | None:
    result = await session.execute(
        text("""
            SELECT id FROM holdings
            WHERE person_id    = :pid
              AND holding_type = 'ppf'
              AND metadata->>'account_number' = :acct
            LIMIT 1
        """),
        {"pid": str(person_id), "acct": account_no},
    )
    row = result.fetchone()
    if row is None:
        return None
    r2 = await session.execute(select(Holding).where(Holding.id == row[0]))
    return r2.scalar_one_or_none()


async def sync_ppf_statement(
    session: AsyncSession,
    person_id: UUID,
    account_no: str | None,
    rows: list[ParsedPPFRow],
    institution: str = "HDFC Bank",
) -> dict:
    if not rows:
        return {
            "created": 0, "updated": 0, "rows_synced": 0,
            "as_of": None, "closing_balance": None,
        }

    holding = await _find_ppf_holding(session, person_id, account_no) if account_no else None
    created = 0
    if holding is None:
        holding = Holding(
            id=uuid.uuid4(),
            person_id=person_id,
            holding_type="ppf",
            nickname="PPF",
            institution=institution,
            currency="INR",
            is_asset=True,
            metadata_={"account_number": account_no} if account_no else {},
        )
        session.add(holding)
        await session.flush()
        created = 1
    elif account_no and not (holding.metadata_ or {}).get("account_number"):
        holding.metadata_ = {**(holding.metadata_ or {}), "account_number": account_no}

    for row in rows:
        await upsert_holding_valuation(
            session, holding.id, row.txn_date, row.closing_balance,
            source="hdfc_ppf_statement",
        )

    await session.commit()
    last = rows[-1]
    return {
        "created": created,
        "updated": 0 if created else 1,
        "rows_synced": len(rows),
        "as_of": str(last.txn_date),
        "closing_balance": float(last.closing_balance),
    }
