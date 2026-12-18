"""
Backfill txn_ref + merge cross-source duplicate transactions.

Why: historical statement rows were ingested before txn_ref was populated, so a
Groww SIP shows up twice — once as the bank statement narration
(`ACH-DR-Groww-0000JT4J5WAAS8AIYI…`) and once as the Axis/Groww alert email
(`…Thank you for buying…`, ref `0000JT4J5WAAS`, a *prefix* of the statement ref).
Same-day, same-amount SIPs defeat the fuzzy Tier-1 matcher, so they were never
deduped. This script fixes both:

  Phase 1 — backfill `txn_ref` from `description_raw` for every row missing one.
  Phase 2 — within each (account, signed amount) group, union rows whose refs
            identify the same event (equal, or one a long-enough prefix of the
            other), and collapse each cluster to a single canonical row.

Survivor = highest source authority (manual > statement > email > sms), then a
row that already has user_category, then the earliest. The survivor keeps the
richest description, inherits user_category/notes/merchant_clean/the longest
ref, and sums observation_count. FK refs (splits, bills.paid_txn_id,
holdings.linked_transaction_id) are repointed before duplicates are deleted.

DRY RUN by default. Pass --apply to write.

Usage:
  DATABASE_URL=postgresql+asyncpg://finos:<pw>@localhost:5432/finos python scripts/dedup_cross_source.py
  DATABASE_URL=... python scripts/dedup_cross_source.py --apply
"""

import asyncio
import os
import sys
from collections import defaultdict

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://finos:devpass@localhost:5432/finos",
)

sys.path.insert(0, ".")
from api.models.transactions import Transaction, TxnType  # noqa: E402
from api.services.matcher import (  # noqa: E402
    _AUTHORITY,
    _extract_forex_tag,
    _forex_merchant_matches,
    _parse_forex_tag,
    _ref_match,
)
from parsers.reference import extract_reference_value  # noqa: E402


def _norm_desc(s: str) -> str:
    """All-whitespace-removed, upper-cased key. Collapses parse variants like
    'GUP TA' vs 'GUPTA' (re-parsed statement line) and a leading 'EMI ' tag that
    one statement export prepends but the other doesn't."""
    key = "".join(s.split()).upper()
    if key.startswith("EMI"):
        key = key[3:]
    return key


async def _merge_cluster(session, cluster, apply: bool, fk_cols) -> None:
    """Collapse a cluster of duplicate rows into the most authoritative survivor."""
    survivor = max(cluster, key=_survivor_key)
    dups = [r for r in cluster if r.id != survivor.id]

    print(f"\n  cluster amt={survivor.amount} acct={str(survivor.account_id)[:8]} "
          f"→ keep [{survivor.source}] {survivor.description_raw[:46]!r}")
    for d in dups:
        print(f"      drop [{d.source}] {d.description_raw[:46]!r} (ref={d.txn_ref})")

    if not apply:
        return

    # Survivor inherits the strongest fields from its duplicates, so the merged
    # row carries the union of what each source knew rather than one source's view.
    if not survivor.user_category:
        for d in dups:
            if d.user_category:
                survivor.user_category = d.user_category
                survivor.user_subcategory = d.user_subcategory
                break
    if not survivor.merchant_clean:
        survivor.merchant_clean = next((d.merchant_clean for d in dups if d.merchant_clean), None)
    if not survivor.notes:
        survivor.notes = next((d.notes for d in dups if d.notes), None)
    if survivor.txn_type == TxnType.standard:
        survivor.txn_type = next((d.txn_type for d in dups if d.txn_type != TxnType.standard), TxnType.standard)
    if not survivor.txn_ref:
        survivor.txn_ref = next((d.txn_ref for d in dups if d.txn_ref), None)
    elif any(d.txn_ref for d in dups):
        survivor.txn_ref = max((r.txn_ref for r in cluster if r.txn_ref), key=len)

    # Time-of-day: alerts carry it, statements never do.
    if survivor.txn_time is None:
        survivor.txn_time = next((d.txn_time for d in sorted(dups, key=_survivor_key) if d.txn_time), None)

    # A settled amount beats a pending 0 placeholder.
    if survivor.amount == 0:
        settled = next((d.amount for d in dups if d.amount != 0), None)
        if settled is not None:
            survivor.amount = settled

    # Keep every source's raw text: the survivor's description first, then each
    # duplicate's, so the SMS wording (balance, card, timestamp) is not lost when
    # the email is the survivor. Forward-only detail on rows that had none.
    if not survivor.category:
        survivor.category = next((d.category for d in dups if d.category), None)
    if survivor.counterparty_id is None:
        survivor.counterparty_id = next((d.counterparty_id for d in dups if d.counterparty_id), None)
    if survivor.merchant_id is None:
        survivor.merchant_id = next((d.merchant_id for d in dups if d.merchant_id), None)
    extra_descs = [d.description_raw for d in dups if d.description_raw and d.description_raw != survivor.description_raw]
    if extra_descs:
        survivor.description_raw = survivor.description_raw + "\n" + "\n".join(extra_descs)

    survivor.is_pending = False
    survivor.observation_count = sum(r.observation_count for r in cluster)

    # Repoint FKs, then delete the duplicates.
    for d in dups:
        for tbl, col in fk_cols:
            await session.execute(
                text(f"UPDATE {tbl} SET {col} = :s WHERE {col} = :d"),
                {"s": survivor.id, "d": d.id},
            )
        await session.delete(d)


def _survivor_key(t: Transaction):
    # higher is better: authority, then has user_category, then earliest created.
    return (
        _AUTHORITY.get(t.source, 0),
        1 if t.user_category else 0,
        -t.created_at.timestamp(),
    )


# Cross-source reports of one event land within a few days; a matching ref over a
# wider gap is a repeating mandate/account id, not a duplicate — never merge it.
_MAX_DAY_GAP = 5


def _union_find(rows):
    """Cluster rows whose refs match (equal or long-enough prefix) AND are dated close together."""
    parent = list(range(len(rows)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i, j):
        parent[find(i)] = find(j)

    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            if (
                _ref_match(rows[i].txn_ref, rows[j].txn_ref)
                and abs((rows[i].txn_date - rows[j].txn_date).days) <= _MAX_DAY_GAP
            ):
                union(i, j)

    clusters = defaultdict(list)
    for i, r in enumerate(rows):
        clusters[find(i)].append(r)
    return [c for c in clusters.values() if len(c) > 1]


async def run(apply: bool) -> None:
    engine = create_async_engine(DATABASE_URL)
    Session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with Session() as session:
        # Discover EVERY FK that references transactions.id so a deleted duplicate
        # can never orphan a child row (splits, bills, email_messages,
        # ingest_events, holding_flows, …) — robust to schema drift.
        fk_cols = [
            (r.table_name, r.column_name)
            for r in (await session.execute(text("""
                SELECT tc.table_name, kcu.column_name
                FROM information_schema.table_constraints tc
                JOIN information_schema.key_column_usage kcu
                  ON tc.constraint_name = kcu.constraint_name
                JOIN information_schema.constraint_column_usage ccu
                  ON tc.constraint_name = ccu.constraint_name
                WHERE tc.constraint_type = 'FOREIGN KEY'
                  AND ccu.table_name = 'transactions' AND ccu.column_name = 'id'
            """))).all()
        ]
        print(f"FK columns to repoint on merge: {fk_cols}")

        # ── Phase 1: backfill txn_ref ──────────────────────────────────────────
        rows = list((await session.execute(
            select(Transaction).where(Transaction.txn_ref.is_(None))
        )).scalars())
        backfilled = 0
        for t in rows:
            ref = extract_reference_value(t.description_raw)
            if ref:
                t.txn_ref = ref
                backfilled += 1
        print(f"Phase 1: backfilled txn_ref on {backfilled}/{len(rows)} null-ref rows")
        if apply:
            await session.commit()

        # ── Phase 2: merge cross-source duplicates by reference ────────────────
        ref_rows = list((await session.execute(
            select(Transaction).where(Transaction.txn_ref.isnot(None))
        )).scalars())
        ref_groups: dict[tuple, list] = defaultdict(list)
        for t in ref_rows:
            ref_groups[(t.account_id, t.amount < 0, t.amount)].append(t)

        p2_clusters = p2_rows = 0
        for rows in ref_groups.values():
            if len(rows) < 2:
                continue
            for cluster in _union_find(rows):
                p2_clusters += 1
                p2_rows += len(cluster) - 1
                await _merge_cluster(session, cluster, apply, fk_cols)
        print(f"\nPhase 2 (by reference): {p2_clusters} clusters, {p2_rows} rows to remove")

        # ── Phase 3: merge statement re-ingestion dups (whitespace variants) ───
        # Same account+date+amount and identical whitespace-stripped text → the
        # same line parsed twice from overlapping statement files (e.g. the bank's
        # PDF tokenized "GUPTA" as "GUP TA"). Exact date + normalized text makes
        # this safe; distinct events (ATM seq numbers, different payees) differ.
        all_rows = list((await session.execute(select(Transaction))).scalars())
        norm_groups: dict[tuple, list] = defaultdict(list)
        for t in all_rows:
            key = (t.account_id, t.txn_date, t.amount, _norm_desc(t.description_raw))
            norm_groups[key].append(t)

        p3_clusters = p3_rows = 0
        for cluster in norm_groups.values():
            if len(cluster) < 2:
                continue
            p3_clusters += 1
            p3_rows += len(cluster) - 1
            await _merge_cluster(session, cluster, apply, fk_cols)
        print(f"\nPhase 3 (whitespace re-ingestion): {p3_clusters} clusters, {p3_rows} rows to remove")

        # ── Phase 4: retroactive Tier-1 — unambiguous 1:1 cross-source pairs ────
        # Same account+date+amount with EXACTLY two rows from two different
        # sources (e.g. one statement + one HDFC alert email that share no
        # reference). This is the same "exactly one candidate → same event" rule
        # the live matcher applies at ingest; the strict 2-row guard skips the
        # ambiguous n>2 groups (two real ₹100 payments + their two alerts).
        all_rows = list((await session.execute(select(Transaction))).scalars())
        pair_groups: dict[tuple, list] = defaultdict(list)
        for t in all_rows:
            pair_groups[(t.account_id, t.txn_date, t.amount)].append(t)

        p4_clusters = p4_rows = 0
        for cluster in pair_groups.values():
            if len(cluster) != 2:
                continue
            if len({r.source for r in cluster}) != 2:
                continue  # same-source → never fuzzy-merge
            p4_clusters += 1
            p4_rows += 1
            await _merge_cluster(session, cluster, apply, fk_cols)
        print(f"\nPhase 4 (1:1 cross-source): {p4_clusters} clusters, {p4_rows} rows to remove")

        # ── Phase 5: alert-to-alert forex pairs (SMS ↔ email, amount=0) ────────
        # Both alerts for one foreign swipe are stored with amount=0 and a
        # "[USD 2.00]" tag, so Phases 2-4 (which group by amount) never see them.
        # Group by the tag instead and merge sms+email pairs on the same account
        # and day, using merchant overlap as the identity check.
        all_rows = list((await session.execute(select(Transaction))).scalars())
        fx_groups: dict[tuple, list] = defaultdict(list)
        for t in all_rows:
            fx = _parse_forex_tag(_extract_forex_tag(t.description_raw))
            if fx and t.amount == 0 and t.source in ("sms", "email"):
                fx_groups[(t.account_id, t.txn_date, fx)].append(t)

        p5_clusters = p5_rows = 0
        for cluster in fx_groups.values():
            sources = {r.source for r in cluster}
            if len(cluster) < 2 or sources != {"sms", "email"}:
                continue  # need exactly one sms + one (or more) email
            sms_rows = [r for r in cluster if r.source == "sms"]
            email_rows = [r for r in cluster if r.source == "email"]
            if len(sms_rows) != 1:
                continue  # multiple SMS alerts → ambiguous, leave for manual review
            pair = [sms_rows[0]] + email_rows
            if not all(
                _forex_merchant_matches(sms_rows[0].merchant_clean, e.description_raw)
                or _forex_merchant_matches(e.merchant_clean, sms_rows[0].description_raw)
                for e in email_rows
            ):
                continue  # different merchant → not the same event
            p5_clusters += 1
            p5_rows += len(pair) - 1
            await _merge_cluster(session, pair, apply, fk_cols)
        print(f"\nPhase 5 (forex alert pairs): {p5_clusters} clusters, {p5_rows} rows to remove")

        if apply:
            await session.commit()
            print("\nCommitted.")
        else:
            print("\nDRY RUN — nothing written. Re-run with --apply to commit.")


if __name__ == "__main__":
    asyncio.run(run(apply="--apply" in sys.argv))
