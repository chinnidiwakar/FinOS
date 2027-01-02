"""
Cross-source transaction matcher.

One real-world financial event may be reported by several sources (SMS first,
then the bank/CC statement). This module ensures the canonical `transactions`
table holds exactly ONE row per event. A bank SMS is treated as confirmed
proof, same as a bank email. A row stays pending only while required fields
are still missing, such as an unsettled forex alert with no INR amount.

Tiers (first hit wins), per the dedup design doc:
  Tier 0 — same account + same txn_ref + same direction  (deterministic)
  Tier 1 — no usable ref: same account + same signed amount + same direction
           + |date diff| ≤ window, and EXACTLY ONE candidate
           (multiple candidates → ambiguous → do NOT merge; bias against false merge)

Source authority (who wins on conflicting fields): manual > statement > sms.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date, time, timedelta
from decimal import Decimal, InvalidOperation
from uuid import UUID, uuid4

from sqlalchemy import func, literal, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from api.models.transactions import Transaction, TxnType
from api.repos.transactions import compute_source_row_hash

logger = logging.getLogger(__name__)

# Source authority ranking — higher wins on field conflicts.
# email alerts carry richer context & confirmation than raw SMS, while
# statements are authoritative over both; manual overrides everything.
_AUTHORITY = {"manual": 4, "statement": 3, "email": 2, "sms": 1}

# Tier-1 date windows by source (days). Cards lag posting more than UPI.
_WINDOW_DAYS = {"statement": 3, "email": 3, "sms": 3}

# Tier 0 guards. A mandate/account ref (UMRN, RD account no) repeats every
# month, so a ref match across a far-apart date is two installments, not one
# event. Card swipes post up to ~10 days after the alert, so the guard is wide
# enough not to break alert→statement matching.
_TIER0_MAX_DAY_GAP = 45
# Upper bound on Tier-1 candidates fetched. When the query hits this cap the
# result may be truncated, so an apparent "exactly one" is NOT trusted.
_TIER1_CANDIDATE_LIMIT = 20

# Some banks print a *truncated* reference in their alert emails while the
# statement carries the full one (e.g. Axis email "0000JT4J5WAAS" vs statement
# "0000JT4J5WAAS8AIYI260901320352"). Treat refs as the same event when one is a
# prefix of the other, but only above this length so short numeric RRNs can't
# collide by accident.
_MIN_PREFIX_LEN = 10
_FOREX_TAG_RE = re.compile(r"^\[([A-Z]{3}\s+[\d,]+(?:\.\d+)?)\]\s*")
_FOREX_TAG_PARTS_RE = re.compile(r"^([A-Z]{3})\s+([\d,]+(?:\.\d+)?)$")


def _extract_forex_tag(description_raw: str | None) -> str | None:
    if not description_raw:
        return None
    m = _FOREX_TAG_RE.match(description_raw)
    return m.group(1) if m else None


def _parse_forex_tag(tag: str | None) -> tuple[str, Decimal] | None:
    """Split a tag body like 'USD 2.00' into (currency, amount)."""
    if not tag:
        return None
    m = _FOREX_TAG_PARTS_RE.match(tag.strip())
    if not m:
        return None
    try:
        return m.group(1), Decimal(m.group(2).replace(",", ""))
    except InvalidOperation:
        return None


def _norm_alnum(s: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def _forex_merchant_matches(merchant: str | None, stmt_desc: str | None) -> bool:
    """True when a forex alert's merchant matches a statement description."""
    m_raw = (merchant or "").strip()
    d_norm = _norm_alnum(stmt_desc)
    if not m_raw or not d_norm:
        return False
    m_norm = _norm_alnum(m_raw)
    if len(m_norm) >= 4 and m_norm in d_norm:
        return True
    # Try longest alphanumeric token (handles prefixes like "SC* STACKSOCIAL" or "UPI_FOO")
    tokens = [t for t in re.findall(r"[A-Za-z0-9]{4,}", m_raw)]
    if not tokens:
        return False
    longest = max(tokens, key=len).upper()
    return longest in d_norm


def _normalize_ref(ref: str | None) -> str | None:
    """Uppercase alphanumeric normalization so refs match across sources."""
    if not ref:
        return None
    import re
    norm = re.sub(r"[^A-Z0-9]", "", ref.upper())
    return norm or None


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
    # foreign-currency card alert: the original value. amount is then 0 (unless
    # the alert carried an INR figure) and the statement settles the INR.
    fx_currency: str | None = None
    fx_amount: Decimal | None = None


def _effective_fx(
    fx_currency: str | None, fx_amount: Decimal | None, description_raw: str | None
) -> tuple[str, Decimal] | None:
    """Typed forex fields, falling back to the "[USD 2.00]" description prefix
    for rows written before the columns existed."""
    if fx_currency and fx_amount is not None:
        return fx_currency, fx_amount
    return _parse_forex_tag(_extract_forex_tag(description_raw))


def _authority(source: str) -> int:
    return _AUTHORITY.get(source, 0)


def _confidence_for(source: str) -> str:
    if source == "manual":
        return "manual"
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
    c_ref = _normalize_ref(c.txn_ref)

    # ── Tier 0: reference match (deterministic) ───────────────────────────────
    match: Transaction | None = None
    if c_ref:
        ref = c_ref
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
        rows = [
            t for t in res.scalars()
            if _ref_match(ref, t.txn_ref)
            and abs((t.txn_date - c.txn_date).days) <= _TIER0_MAX_DAY_GAP
        ]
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
        norm_col = func.upper(
            func.regexp_replace(
                func.regexp_replace(Transaction.description_raw, r"^\[[A-Z]{3}\s+[\d,.]+\]\s*", ""),
                r"\s", "", "g",
            )
        )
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
    # Tier 1 exists ONLY to merge an SMS/email row when the statement arrives
    # with no matching ref (card swipes, ATM, etc.).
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
            ).limit(_TIER1_CANDIDATE_LIMIT)
        )
        fetched = list(res.scalars())
        # A full page may be truncated: rows beyond the cap are invisible, so an
        # apparent single candidate could really be one of many. Don't merge.
        truncated = len(fetched) >= _TIER1_CANDIDATE_LIMIT
        if truncated:
            logger.info(
                "matcher: Tier-1 candidate query hit its %d-row cap for amount=%s acct=%s "
                "date=%s — not merging (cannot prove uniqueness)",
                _TIER1_CANDIDATE_LIMIT, c.amount, c.account_id, c.txn_date,
            )
        c_fx_tier1 = _effective_fx(c.fx_currency, c.fx_amount, c.description_raw)
        cands = [
            t for t in fetched
            # (b) one side must be SMS or email (the provisional being confirmed)
            if {c.source, t.source} & {"sms", "email"}
            # (c) refs present on both sides and not matching → different events
            and not (c_ref and t.txn_ref and not _ref_match(c_ref, _normalize_ref(t.txn_ref) or t.txn_ref))
            # (d) forex alerts all share amount=0, so a plain amount match is
            # meaningless between them — Tier 1.6 compares currency+amount+merchant.
            and not (c_fx_tier1 or _effective_fx(t.fx_currency, t.fx_amount, t.description_raw))
        ]
        # Exactly one candidate → confident same-event. Multiple → check the exact
        # calendar date before giving up: a recurring same-amount merchant (e.g. a
        # daily kirana UPI payment) can have several candidates inside the wide
        # window while still having exactly one on the *same day* as the incoming
        # alert — that one is still an unambiguous match. Only truly ambiguous
        # (0 or 2+ same-day candidates) falls back to "don't merge".
        if len(cands) == 1 and not truncated:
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

    # ── Tier 1.5: Forex reconciliation (pending 0-INR alert ↔ statement INR) ───
    # Non-INR SMS/email alerts are stored with amount=0 and "[USD 1.36] ..." in
    # description_raw because banks only settle the realized INR amount on the
    # monthly statement. Bridge the two by (account, date ± window, merchant).
    if match is None:
        lo, hi = c.txn_date - timedelta(days=window), c.txn_date + timedelta(days=window)
        c_fx_tag = _extract_forex_tag(c.description_raw)
        if c.source == "statement" and c.amount < 0:
            res = await session.execute(
                select(Transaction).where(
                    Transaction.account_id == c.account_id,
                    Transaction.amount == Decimal("0.00"),
                    Transaction.txn_date >= lo,
                    Transaction.txn_date <= hi,
                    Transaction.source.in_(("sms", "email")),
                    Transaction.description_raw.like("[%]%"),
                ).limit(10)
            )
            fx_cands = [
                t for t in res.scalars()
                if _extract_forex_tag(t.description_raw)
                and _forex_merchant_matches(t.merchant_clean, c.description_raw)
            ]
            if len(fx_cands) == 1:
                match = fx_cands[0]
            elif len(fx_cands) > 1:
                same_day = [t for t in fx_cands if t.txn_date == c.txn_date]
                if len(same_day) == 1:
                    match = same_day[0]
        elif c.source in ("sms", "email") and c.amount == Decimal("0.00") and c_fx_tag:
            res = await session.execute(
                select(Transaction).where(
                    Transaction.account_id == c.account_id,
                    Transaction.source == "statement",
                    Transaction.amount < 0,
                    Transaction.txn_date >= lo,
                    Transaction.txn_date <= hi,
                ).limit(10)
            )
            fx_cands = [
                t for t in res.scalars()
                if _forex_merchant_matches(c.merchant_clean, t.description_raw)
            ]
            if len(fx_cands) == 1:
                match = fx_cands[0]
            elif len(fx_cands) > 1:
                same_day = [t for t in fx_cands if t.txn_date == c.txn_date]
                if len(same_day) == 1:
                    match = same_day[0]

    # ── Tier 1.6: alert-to-alert forex match (SMS ↔ email before statement) ────
    # Tier 1.5 only bridges an alert to a *statement* row, so the SMS and the
    # email for the same card swipe both stay as separate pending rows until the
    # statement arrives. Both carry the same "[USD 2.00]" tag, account and day,
    # so match them directly on (currency, amount, merchant overlap).
    if match is None and c.source in ("sms", "email"):
        c_fx = _effective_fx(c.fx_currency, c.fx_amount, c.description_raw)
        if c_fx and c.amount == Decimal("0.00"):
            lo, hi = c.txn_date - timedelta(days=window), c.txn_date + timedelta(days=window)
            res = await session.execute(
                select(Transaction).where(
                    Transaction.account_id == c.account_id,
                    Transaction.amount == Decimal("0.00"),
                    Transaction.source.in_(("sms", "email")),
                    Transaction.source != c.source,
                    Transaction.txn_date >= lo,
                    Transaction.txn_date <= hi,
                ).limit(10)
            )
            c_currency, c_fx_amount = c_fx
            fx_alerts = []
            for t in res.scalars():
                t_fx = _effective_fx(t.fx_currency, t.fx_amount, t.description_raw)
                if not t_fx or t_fx != (c_currency, c_fx_amount):
                    continue
                # Merchant overlap guards against two distinct foreign swipes of
                # the exact same amount on the same card within the window.
                if _forex_merchant_matches(c.merchant_clean, t.description_raw) or (
                    _forex_merchant_matches(t.merchant_clean, c.description_raw)
                ):
                    fx_alerts.append(t)
            if len(fx_alerts) == 1:
                match = fx_alerts[0]
            elif len(fx_alerts) > 1:
                same_day = [t for t in fx_alerts if t.txn_date == c.txn_date]
                if len(same_day) == 1:
                    match = same_day[0]

    # ── Apply outcome ─────────────────────────────────────────────────────────
    if match is not None:
        incoming_rank = _authority(c.source)
        existing_rank = _authority(match.source)
        locked = set(match.locked_fields or [])

        # Fill missing gaps from either source regardless of authority rank
        if match.txn_time is None and c.txn_time is not None:
            match.txn_time = c.txn_time
        if c_ref and (
            not match.txn_ref
            or (_ref_match(c_ref, match.txn_ref) and len(c_ref) > len(match.txn_ref))
        ):
            match.txn_ref = c_ref
        if "merchant_clean" not in locked and c.merchant_clean and (
            not match.merchant_clean
            or ("@" in match.merchant_clean and "@" not in c.merchant_clean)
        ):
            match.merchant_clean = c.merchant_clean
        if (
            "txn_type" not in locked
            and match.txn_type == TxnType.standard
            and c.txn_type != TxnType.standard
        ):
            match.txn_type = c.txn_type
        # Forex metadata: keep whichever side knows the foreign value, and record
        # the settled INR once a row carrying a real amount merges in.
        c_fx = _effective_fx(c.fx_currency, c.fx_amount, c.description_raw)
        if c_fx and not _effective_fx(match.fx_currency, match.fx_amount, match.description_raw):
            match.fx_currency, match.fx_amount = c_fx
        if match.fx_currency and c.amount != Decimal("0.00") and match.fx_inr_amount is None:
            match.fx_inr_amount = c.amount

        if incoming_rank > existing_rank:
            # Incoming is more authoritative (e.g. statement upgrading an SMS/email row,
            # or email upgrading a provisional SMS row).
            # Authoritative amount/date/description win UNLESS the user has edited
            # and locked that field; user_category is always sacred.
            if "description_raw" not in locked:
                existing_fx_tag = _extract_forex_tag(match.description_raw)
                incoming_fx_tag = _extract_forex_tag(c.description_raw)
                new_desc = c.description_raw
                if existing_fx_tag and not incoming_fx_tag:
                    new_desc = f"[{existing_fx_tag}] {c.description_raw}"

                # The losing source's wording (card, balance, timestamp) is the only
                # place some details ever appear, so keep it appended rather than
                # discarding it. Skipped when one text already contains the other.
                loser_desc = match.description_raw
                if (
                    loser_desc
                    and loser_desc not in new_desc
                    and new_desc not in loser_desc
                ):
                    new_desc = f"{new_desc}\n{loser_desc}"
                match.description_raw = new_desc

            if "amount" not in locked:
                match.amount = c.amount
            if "txn_date" not in locked:
                match.txn_date = c.txn_date
            if "source" not in locked:
                match.source = c.source
            # A forex alert carries amount=0 until the statement settles the INR
            # value; it must not be presented as a confirmed row meanwhile.
            if c.amount == Decimal("0.00"):
                match.is_pending = True
                match.confidence = "provisional"
            else:
                match.is_pending = False
                match.confidence = "manual" if match.user_category else _confidence_for(c.source)
            match.observation_count += 1
            # Refresh idempotency key to the now-authoritative content so a
            # re-upload of the same statement is a no-op. Only when no other row
            # holds it, otherwise the UNIQUE constraint would raise.
            new_hash = compute_source_row_hash(
                c.account_id, match.txn_date, match.amount, match.description_raw, c.balance
            )
            taken = await session.scalar(
                select(Transaction.id).where(
                    Transaction.source_row_hash == new_hash,
                    Transaction.id != match.id,
                )
            )
            if taken is None:
                match.source_row_hash = new_hash
            return match.id, "merged"
        else:
            # Incoming is same-or-less authoritative (e.g. SMS/email after statement).
            # Preserve any forex tag onto the statement row if it didn't have one yet.
            incoming_fx_tag = _extract_forex_tag(c.description_raw)
            if (
                "description_raw" not in locked
                and incoming_fx_tag
                and not _extract_forex_tag(match.description_raw)
            ):
                match.description_raw = f"[{incoming_fx_tag}] {match.description_raw}"
            match.observation_count += 1
            return match.id, "duplicate"

    # ── No match → insert new canonical row ───────────────────────────────────
    source_row_hash = compute_source_row_hash(
        c.account_id, c.txn_date, c.amount, c.description_raw, c.balance
    )
    txn_id = uuid4()
    c_fx = _effective_fx(c.fx_currency, c.fx_amount, c.description_raw)
    # A forex alert whose INR is not yet known is incomplete, so it stays
    # pending/provisional for SMS and email alike. A normal bank SMS with a
    # real amount is confirmed proof, same as a bank email.
    incomplete = c_fx is not None and c.amount == Decimal("0.00")
    is_pending = incomplete
    confidence = "provisional" if incomplete else _confidence_for(c.source)
    stmt = (
        pg_insert(Transaction)
        .values(
            id=txn_id,
            account_id=c.account_id,
            person_id=c.person_id,
            txn_date=c.txn_date,
            txn_time=c.txn_time,
            amount=c.amount,
            fx_currency=c_fx[0] if c_fx else None,
            fx_amount=c_fx[1] if c_fx else None,
            txn_type=c.txn_type,
            description_raw=c.description_raw,
            merchant_clean=c.merchant_clean,
            source_row_hash=source_row_hash,
            source=c.source,
            txn_ref=c_ref,
            is_pending=is_pending,
            confidence=confidence,
            observation_count=1,
        )
        .on_conflict_do_nothing(index_elements=["source_row_hash"])
        .returning(Transaction.id)
    )
    res = await session.execute(stmt)
    row = res.first()
    if row:
        inserted = await session.get(Transaction, row[0]) if hasattr(session, "get") else None
        if isinstance(inserted, Transaction) and inserted.person_id == c.person_id:
            from api.services.merchant_matching import match_new_transactions
            await match_new_transactions(session, c.person_id, [inserted])
        return row[0], "inserted"

    # ON CONFLICT fired — exact re-ingestion of an identical row. Idempotent no-op.
    existing = await session.execute(
        select(Transaction.id).where(Transaction.source_row_hash == source_row_hash)
    )
    eid = existing.scalar_one()
    return eid, "duplicate"
