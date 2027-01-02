"""
Shared statement-file ingest service.

Factors out the parse → match_or_insert → categorize loop so it can be
called from both the browser upload path (statements.py routes) and the
email attachment path (email_ingest.py) without duplicating logic.

Returns (inserted, skipped) counts.
"""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from api.models.transactions import TxnType
from api.repos.bills import upsert_bill
from api.repos.holdings import upsert_holding_valuation
from api.services.categorization import apply_rules
from api.services.matcher import Candidate, match_or_insert
from api.services.parser_registry import find_parser
from parsers.base import BaseParser
from parsers.reference import _norm as normalize_ref, extract_reference_value
from parsers.sms_parser import _classify

logger = logging.getLogger(__name__)


async def _run_ingest(
    db: AsyncSession,
    parser: BaseParser,
    path: Path,
    holding_id: UUID,
    person_id: UUID,
    *,
    source: str = "manual",
    source_ref: str | None = None,
    run_categorization: bool = True,
) -> tuple[int, int]:
    """Core parse → match → bill upsert logic shared by all entry points."""
    parsed_txns = parser.parse(path)

    # Upsert CC bill from statement summary BEFORE processing transactions.
    # Bill creation is independent of transaction count — a zero-spend month
    # still has a due date and minimum payment and must not be silently dropped.
    summary = parser.statement_summary(path)
    if summary is not None and summary.due_date is not None:
        biller = parser.bank_name or type(parser).__name__
        # upsert_bill dedups on (person_id, kind, biller, due_date) — without the
        # card's last4, two different cards from the same bank whose due dates land
        # on the same day collapse into one bill, silently overwriting each other's
        # amount/account_id (hit in prod: two Axis cards both due 08/07, one's
        # statement clobbered the other's).
        if summary.last4:
            biller = f"{biller} ••{summary.last4}"
        await upsert_bill(
            db,
            person_id=person_id,
            kind="cc_statement",
            biller=biller,
            due_date=summary.due_date,
            amount_due=summary.total_due,
            min_due=summary.min_due,
            account_id=holding_id,
            statement_period=summary.statement_period or None,
            source=source,
            source_ref=source_ref,
            category="credit_card",
        )
        await db.commit()
        logger.info(
            "statement_ingest: bill upserted biller=%s due=%s amount=%s",
            biller, summary.due_date, summary.total_due,
        )
        # A matching payment may already be on file → settle immediately.
        try:
            from api.services.bills import reconcile_bills
            await reconcile_bills(db, person_id)
        except Exception:
            logger.exception("statement_ingest: bill reconciliation failed (non-fatal)")

    if not parsed_txns:
        logger.info("statement_ingest: parser returned 0 transactions for '%s'", path.name)
        return 0, 0

    inserted = skipped = 0
    for t in parsed_txns:
        txn_ref = (
            normalize_ref(t.reference) if t.reference else None
        ) or extract_reference_value(t.description_raw)
        raw_type = t.extra.get("txn_type") if t.extra else None
        txn_type = (
            raw_type if raw_type and raw_type != TxnType.standard
            else _classify(t.extra.get("merchant_clean") if t.extra else None, t.description_raw)
        )
        candidate = Candidate(
            account_id=holding_id,
            person_id=person_id,
            txn_date=t.txn_date,
            amount=t.amount,
            description_raw=t.description_raw,
            source="statement",
            txn_type=txn_type,
            txn_ref=txn_ref,
            merchant_clean=t.extra.get("merchant_clean") if t.extra else None,
            balance=t.balance,
        )
        _, status = await match_or_insert(db, candidate)
        await db.commit()
        if status in ("inserted", "merged"):
            inserted += 1
        else:
            skipped += 1

    # Persist holding valuation from statement balance
    stmt_bal = parser.statement_balance(path)
    if stmt_bal is not None:
        await upsert_holding_valuation(db, holding_id, stmt_bal[1], stmt_bal[0])
    else:
        txns_with_balance = [
            (t.txn_date, t.balance) for t in parsed_txns if t.balance is not None
        ]
        if txns_with_balance:
            # On the latest statement date, use the last row in document order
            # (the closing balance after that day's transactions), not the first.
            latest_date, latest_balance = max(
                enumerate(txns_with_balance),
                key=lambda pair: (pair[1][0], pair[0]),
            )[1]
            await upsert_holding_valuation(db, holding_id, latest_date, latest_balance)

    if run_categorization:
        try:
            await apply_rules(db, person_id)
        except Exception:
            logger.exception("statement_ingest: categorization failed (non-fatal)")

    if inserted:
        # A statement (e.g. a savings account) may carry a cc_payment txn that
        # settles a bill on a different holding — sweep again beyond the
        # summary-branch reconcile above, which only fires for CC statements.
        try:
            from api.services.bills import reconcile_bills
            await reconcile_bills(db, person_id)
        except Exception:
            logger.exception("statement_ingest: bill reconciliation failed (non-fatal)")

    logger.info(
        "statement_ingest: %s → inserted=%d skipped=%d (holding=%s)",
        path.name, inserted, skipped, holding_id,
    )
    return inserted, skipped


async def ingest_statement_file(
    db: AsyncSession,
    holding_id: UUID,
    person_id: UUID,
    path: Path,
    password: str | None = None,
    run_categorization: bool = True,
    source: str = "manual",
    source_ref: str | None = None,
) -> tuple[int, int]:
    """
    Parse `path` with the registered parser registry, ingest transactions,
    and upsert a bill record if the parser provides a statement summary.

    Returns (inserted, skipped).
    Raises ValueError if no parser matches.
    """
    from api.models.holdings import Holding
    holding = await db.get(Holding, holding_id)
    holding_type = holding.holding_type if holding else None
    parser = find_parser(path, password=password, holding_type=holding_type)
    if parser is None:
        # Check if a parser exists for a *different* account type so we give a clear error
        other = find_parser(path, password=password)
        if other is not None and holding_type and other.account_type and other.account_type != holding_type:
            raise ValueError(
                f"Statement '{path.name}' is a {other.account_type.replace('_', ' ')} statement, "
                f"but the selected holding is a {holding_type.replace('_', ' ')}."
            )
        raise ValueError(f"No parser matched '{path.name}'")
    return await _run_ingest(
        db, parser, path, holding_id, person_id,
        source=source, source_ref=source_ref,
        run_categorization=run_categorization,
    )


async def ingest_statement_bytes(
    db: AsyncSession,
    holding_id: UUID,
    person_id: UUID,
    filename: str,
    content: bytes,
    candidate_passwords: list[str],
    source: str = "email",
    source_ref: str | None = None,
    run_categorization: bool = True,
    return_password: bool = False,
) -> tuple[int, int] | tuple[int, int, str | None]:
    """
    Email attachment path: write `content` to a temp file, try each candidate
    password in order until a parser matches, then delegate to the shared core.

    Returns (inserted, skipped) — or (inserted, skipped, working_password) when
    `return_password=True` (callers persist a learned non-derivable password such
    as the IDBI Customer ID as a holding override).
    Raises ValueError if no parser/password combination succeeds.
    """
    suffix = Path(filename).suffix or ".pdf"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)

    try:
        from api.models.holdings import Holding
        holding = await db.get(Holding, holding_id)
        holding_type = holding.holding_type if holding else None
        candidates: list[str | None] = list(candidate_passwords) if candidate_passwords else [None]
        parser: BaseParser | None = None
        working_password: str | None = None
        for pw in candidates:
            p = find_parser(tmp_path, password=pw, holding_type=holding_type)
            if p is not None:
                parser = p
                working_password = pw
                break

        if parser is None:
            raise ValueError(
                f"No parser matched '{filename}' with {len(candidates)} candidate password(s)"
            )

        logger.info(
            "statement_ingest: bytes path matched %s for '%s' (password hint: %s)",
            type(parser).__name__, filename, "****" if working_password else "none",
        )
        try:
            inserted, skipped = await _run_ingest(
                db, parser, tmp_path, holding_id, person_id,
                source=source, source_ref=source_ref,
                run_categorization=run_categorization,
            )
            if return_password:
                return inserted, skipped, working_password
            return inserted, skipped
        except ValueError:
            raise
        except Exception as exc:
            # Surface the parser's real failure. pdfplumber/pdfminer exceptions
            # often have an EMPTY str() (e.g. PdfminerException), which used to
            # leave email_messages.error blank and the Activity row unexplained.
            name = type(exc).__name__
            msg = str(exc)[:400]
            raise ValueError(
                f"{type(parser).__name__} could not parse '{filename}': "
                + (f"{name}: {msg}" if msg else name)
            ) from exc
    finally:
        tmp_path.unlink(missing_ok=True)
