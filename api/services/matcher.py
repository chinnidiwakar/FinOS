"""
Cross-source transaction matcher.

One real-world financial event may be reported by several sources (SMS first,
then the bank/CC statement). This module ensures the canonical `transactions`
table holds exactly ONE row per event, upgrading provisional SMS rows to
confirmed when the statement arrives.

Tiers (first hit wins), per the dedup design doc:
  Tier 0 — same account + same txn_ref + same direction  (deterministic)
  Tier 1 — no usable ref: same account + same signed amount + same direction
           + |date diff| ≤ window, and EXACTLY ONE candidate
           (multiple candidates → ambiguous → do NOT merge; bias against false merge)

Source authority (who wins on conflicting fields): manual > statement > sms.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, time, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import func, literal, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.transactions import Transaction, TxnType
from api.repos.transactions import compute_source_row_hash

logger = logging.getLogger(__name__)

# Source authority ranking — higher wins on field conflicts.
# email alerts (like SMS) yield to the authoritative statement so the statement's
# richer description_raw / txn_ref replaces the alert's short notification text.
_AUTHORITY = {"manual": 3, "statement": 2, "email": 1, "sms": 1}

# Tier-1 date windows by source (days). Cards lag posting more than UPI.
_WINDOW_DAYS = {"statement": 3, "email": 3, "sms": 3}

# Some banks print a *truncated* reference in their alert emails while the
# statement carries the full one (e.g. Axis email "0000JT4J5WAAS" vs statement
# "0000JT4J5WAAS8AIYI260901320352"). Treat refs as the same event when one is a
# prefix of the other, but only above this length so short numeric RRNs can't
# collide by accident.
_MIN_PREFIX_LEN = 10


def _ref_match(a: str, b: str) -> bool:
    """True if two references identify the same event (equal, or one is a long-enough prefix of the other)."""
    if a == b:
        return True
    if len(a) < _MIN_PREFIX_LEN or len(b) < _MIN_PREFIX_LEN:
        return False
    short, long = (a, b) if len(a) <= len(b) else (b, a)
    return long.startswith(short)


@dataclass
class Candidate:
    """Normalized incoming observation to match-or-insert."""
    account_id: UUID
    person_id: UUID
    txn_date: date
    amount: Decimal           # SIGNED: negative = debit/outflow, positive = credit/inflow
    description_raw: str
    source: str               # 'statement' | 'sms' | 'email' | 'manual'
    txn_type: TxnType = TxnType.standard
    txn_ref: str | None = None
    merchant_clean: str | None = None
    balance: Decimal | None = None
    # time-of-day, when the source carries one (sms/email) — statements never do
    txn_time: time | None = None


def _authority(source: str) -> int:
    return _AUTHORITY.get(source, 0)


def _confidence_for(source: str) -> str:
    if source == "manual":
        return "manual"
    if source == "sms":
        return "provisional"
    return "confirmed"


async def match_or_insert(session: AsyncSession, c: Candidate) -> tuple[UUID, str]:
    """
    Match the candidate against existing canonical transactions, or insert a new one.

    Returns (transaction_id, status) where status ∈
        {"inserted", "merged", "duplicate"}.

    - inserted  : no match found → new canonical row
    - merged    : matched an existing row; the more-authoritative source upgraded it
    - duplicate : matched, but the incoming source was not more authoritative (no change)

    Caller commits.
    """
    window = _WINDOW_DAYS.get(c.source, 3)

    # ── Tier 0: reference match (deterministic) ───────────────────────────────
    match: Transaction | None = None
    if c.txn_ref:
        ref = c.txn_ref
        ref_cond = [Transaction.txn_ref == ref]
        if len(ref) >= _MIN_PREFIX_LEN:
            # candidate ref is a prefix of the stored one (truncated alert email),
            # or the stored one is a prefix of the candidate (statement arrives later).
            ref_cond.append(Transaction.txn_ref.like(ref + "%"))
            ref_cond.append(literal(ref).like(Transaction.txn_ref.concat("%")))
        res = await session.execute(
            select(Transaction).where(
                Transaction.account_id == c.account_id,
                Transaction.txn_ref.isnot(None),
                # direction gate: signed amounts must share sign
                (Transaction.amount < 0) == (c.amount < 0),
                or_(*ref_cond),
            ).limit(2)
        )
        # Re-check in Python so the SQL LIKE can't admit a too-short prefix.
        rows = [t for t in res.scalars() if _ref_match(ref, t.txn_ref)]
        if len(rows) == 1:
            match = rows[0]
        # If >1 share a ref+direction (shouldn't happen), fall through to insert-safe path.

    # ── Tier 0.5: same-source content match (handles statement balance drift) ───
    # Problem: HDFC (and other banks) recalculate historical running balances when
    # transactions are backdated. Re-exporting the same statement after a balance
    # correction produces different `balance` values for historical rows, so
    # source_row_hash differs → duplicate inserted despite identical content.
    #
    # Fix: for statement re-uploads, match on (account, date, amount, description)
    # ignoring balance. Description is compared whitespace-insensitively because
    # the same statement line can tokenize differently across exports (e.g.
    # "GUPTA" vs "GUP TA", or a leading "EMI " tag) — otherwise those re-parse as
    # duplicates. If exactly one content match exists → safe to call duplicate.
    # If multiple (e.g. three Groww SIPs on the same day with identical NACH text)
    # → fall through; hash+balance still differentiates them within the same upload.
    if match is None and c.source == "statement":
        norm_col = func.upper(func.regexp_replace(Transaction.description_raw, r"\s", "", "g"))
        norm_val = "".join(c.description_raw.split()).upper()
        res = await session.execute(
            select(Transaction).where(
                Transaction.account_id == c.account_id,
                Transaction.txn_date == c.txn_date,
                Transaction.amount == c.amount,
                norm_col == norm_val,
                Transaction.source == "statement",
            ).limit(5)
        )
        content_matches = list(res.scalars())
        if len(content_matches) == 1:
            match = content_matches[0]
            # Refresh hash so subsequent re-uploads of this same file are no-ops.
            new_hash = compute_source_row_hash(
                c.account_id, c.txn_date, c.amount, c.description_raw, c.balance
            )
            if match.source_row_hash != new_hash:
                match.source_row_hash = new_hash
                logger.debug(
                    "matcher: Tier-0.5 balance drift corrected for acct=%s date=%s amount=%s",
                    c.account_id, c.txn_date, c.amount,
                )

    # ── Tier 1: composite match (no ref, or ref present on only one side) ─────
    # Tier 1 exists ONLY to confirm a provisional SMS/email row when the
    # authoritative source (statement) arrives with no matching ref (card swipes,
    # ATM, etc.).
    # Rules:
    #   a) Cross-source only — never merge two rows from the same source.
    #   b) One side must be SMS or email — prevents two real ₹500 coffees from
    #      collapsing; statement↔statement and email↔email never fuzzy-merge.
    #   c) Provably-distinct refs → skip (both refs present and different).
    if match is None:
        lo, hi = c.txn_date - timedelta(days=window), c.txn_date + timedelta(days=window)
        res = await session.execute(
            select(Transaction).where(
                Transaction.account_id == c.account_id,
                Transaction.amount == c.amount,          # signed → encodes direction
                Transaction.txn_date >= lo,
                Transaction.txn_date <= hi,
                Transaction.source != c.source,          # (a) cross-source only
            ).limit(4)
        )
        cands = [
            t for t in res.scalars()
            # (b) one side must be SMS or email (the provisional being confirmed)
            if {c.source, t.source} & {"sms", "email"}
            # (c) refs present on both sides and different → different events
            and not (c.txn_ref and t.txn_ref and c.txn_ref != t.txn_ref)
        ]
        # Exactly one candidate → confident same-event. Multiple → check the exact
        # calendar date before giving up: a recurring same-amount merchant (e.g. a
        # daily kirana UPI payment) can have several candidates inside the wide
        # window while still having exactly one on the *same day* as the incoming
        # alert — that one is still an unambiguous match. Only truly ambiguous
        # (0 or 2+ same-day candidates) falls back to "don't merge".
        if len(cands) == 1:
            match = cands[0]
        elif len(cands) > 1:
            same_day = [t for t in cands if t.txn_date == c.txn_date]
            if len(same_day) == 1:
                match = same_day[0]
            else:
                logger.info(
                    "matcher: %d ambiguous Tier-1 candidates for amount=%s acct=%s date=%s "
                    "— inserting separately (bias against false merge)",
                    len(cands), c.amount, c.account_id, c.txn_date,
                )

    # ── Apply outcome ─────────────────────────────────────────────────────────
    if match is not None:
        incoming_rank = _authority(c.source)
        existing_rank = _authority(match.source)

        if incoming_rank > existing_rank:
            # Incoming is more authoritative (e.g. statement upgrading an SMS row).
            # Statement amount/date/balance/ref win; preserve user_category (sacred).
            match.amount          = c.amount
            match.txn_date        = c.txn_date
            match.description_raw = c.description_raw
            match.source          = c.source
            match.is_pending      = False
            match.confidence      = "manual" if match.user_category else _confidence_for(c.source)
            if c.txn_ref and not match.txn_ref:
                match.txn_ref = c.txn_ref
            if c.merchant_clean and not match.merchant_clean:
                match.merchant_clean = c.merchant_clean
            # keep the more specific txn_type if the existing one was the default
            if match.txn_type == TxnType.standard and c.txn_type != TxnType.standard:
                match.txn_type = c.txn_type
            match.observation_count += 1
            # Refresh idempotency key to the now-authoritative content so a
            # re-upload of the same statement is a no-op.
            match.source_row_hash = compute_source_row_hash(
                c.account_id, c.txn_date, c.amount, c.description_raw, c.balance
            )
            return match.id, "merged"
        else:
            # Incoming is same-or-less authoritative (e.g. SMS after the statement).
            # Content fields (amount/date/description) stay put — only fill in
            # fields the existing row is genuinely missing (never overwrite a
            # real value), since a less-authoritative source can still carry
            # data the winning one lacks (e.g. a statement has no time-of-day;
            # an SMS/email does). Helps recurring detection and future Tier-0
            # ref matches even on rows that never got "merged".
            if match.txn_time is None and c.txn_time is not None:
                match.txn_time = c.txn_time
            if not match.merchant_clean and c.merchant_clean:
                match.merchant_clean = c.merchant_clean
            if not match.txn_ref and c.txn_ref:
                match.txn_ref = c.txn_ref
            match.observation_count += 1
            return match.id, "duplicate"

    # ── No match → insert new canonical row ───────────────────────────────────
    source_row_hash = compute_source_row_hash(
        c.account_id, c.txn_date, c.amount, c.description_raw, c.balance
    )
    txn_id = uuid4()
    stmt = (
        pg_insert(Transaction)
        .values(
            id=txn_id,
            account_id=c.account_id,
            person_id=c.person_id,
            txn_date=c.txn_date,
            txn_time=c.txn_time,
            amount=c.amount,
            txn_type=c.txn_type,
            description_raw=c.description_raw,
            merchant_clean=c.merchant_clean,
            source_row_hash=source_row_hash,
            source=c.source,
            txn_ref=c.txn_ref,
            is_pending=(c.source == "sms"),
            confidence=_confidence_for(c.source),
            observation_count=1,
        )
        .on_conflict_do_nothing(index_elements=["source_row_hash"])
        .returning(Transaction.id)
    )
    res = await session.execute(stmt)
    row = res.first()
    if row:
        return row[0], "inserted"

    # ON CONFLICT fired — exact re-ingestion of an identical row. Idempotent no-op.
    existing = await session.execute(
        select(Transaction.id).where(Transaction.source_row_hash == source_row_hash)
    )
    eid = existing.scalar_one()
    return eid, "duplicate"
