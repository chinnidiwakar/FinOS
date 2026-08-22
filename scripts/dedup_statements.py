#!/usr/bin/env python3
"""
Statement deduplication diagnostic and repair tool.

Finds transactions that have the same (account, date, amount, description, source=statement)
but different source_row_hash values — caused by bank running-balance drift between
statement exports (HDFC and others sometimes recalculate historical closing balances
when new transactions are backdated).

Usage:
    python scripts/dedup_statements.py           # report only
    python scripts/dedup_statements.py --fix     # report + delete older duplicates

Exit codes:
    0 — no duplicates found (or all fixed)
    1 — duplicates found (in report-only mode)
    2 — error
"""

import argparse
import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import asyncpg


async def run(db_url: str, fix: bool) -> int:
    # Strip the SQLAlchemy driver suffix regardless of how the URL arrived —
    # the argparse default already did this, but an explicit --db-url (e.g.
    # from validate.sh, which forwards $DATABASE_URL as-is to all three
    # scripts) bypassed it, unlike validate_schema.py/validate_data.py which
    # both strip it unconditionally in their own run().
    db_url = db_url.replace("+asyncpg", "")
    try:
        conn = await asyncpg.connect(db_url)
    except Exception as e:
        print(f"ERROR: could not connect to DB: {e}", file=sys.stderr)
        return 2

    # Find all groups with >1 statement row for the same logical transaction
    # (same account + date + amount + description, ignoring balance-derived hash)
    groups = await conn.fetch("""
        SELECT
            t.account_id,
            h.nickname                                   AS account_name,
            p.name                                       AS person_name,
            t.txn_date,
            t.amount,
            t.description_raw,
            count(*)                                     AS cnt,
            array_agg(t.id          ORDER BY t.created_at DESC) AS ids,
            array_agg(t.created_at  ORDER BY t.created_at DESC) AS created_ats,
            array_agg(t.source_row_hash ORDER BY t.created_at DESC) AS hashes,
            array_agg(COALESCE(t.user_category, t.category) ORDER BY t.created_at DESC) AS cats
        FROM transactions t
        JOIN holdings h ON h.id = t.account_id
        JOIN persons  p ON p.id = t.person_id
        WHERE t.source = 'statement'
        GROUP BY t.account_id, h.nickname, p.name, t.txn_date, t.amount, t.description_raw
        HAVING count(*) > 1
        ORDER BY t.txn_date DESC, count(*) DESC
    """)

    if not groups:
        print("No statement duplicates found. DB is clean.")
        await conn.close()
        return 0

    total_extra_rows = sum(int(g["cnt"]) - 1 for g in groups)
    print(f"Found {len(groups)} duplicate group(s) — {total_extra_rows} extra row(s) to remove\n")

    ids_to_delete = []

    for g in groups:
        cnt      = int(g["cnt"])
        ids      = g["ids"]
        times    = g["created_ats"]
        hashes   = g["hashes"]
        cats     = g["cats"]
        desc     = g["description_raw"]
        desc_preview = (desc[:60] + "…") if len(desc) > 60 else desc
        # Collapse newlines for display
        desc_preview = desc_preview.replace("\n", "↵")

        print(f"  {g['txn_date']}  ₹{float(g['amount']):>12,.2f}  [{g['person_name']} / {g['account_name']}]  ({cnt} copies)")
        print(f"  desc: {desc_preview!r}")

        for i, (tid, ts, h, cat) in enumerate(zip(ids, times, hashes, cats)):
            marker = "KEEP  " if i == 0 else "DELETE"
            print(f"    {marker}  {ts.strftime('%Y-%m-%d %H:%M:%S')}  hash={h[:16]}…  cat={cat or '—'}")
            if i > 0:
                ids_to_delete.append(tid)
        print()

    if not fix:
        print(f"Run with --fix to delete the {len(ids_to_delete)} older duplicate row(s).")
        await conn.close()
        return 1

    # ── Delete older duplicates ───────────────────────────────────────────────
    # Safety: only delete rows without a user_category (user hasn't manually
    # categorized them). If the older duplicate has user_category and the newer
    # doesn't, warn and skip so user data is never silently dropped.
    safe_to_delete = []
    skipped = []

    rows_info = await conn.fetch(
        "SELECT id, user_category FROM transactions WHERE id = ANY($1::uuid[])",
        ids_to_delete,
    )
    rows_by_id = {r["id"]: r for r in rows_info}

    for tid in ids_to_delete:
        info = rows_by_id.get(tid)
        if info and info["user_category"]:
            skipped.append(tid)
        else:
            safe_to_delete.append(tid)

    if skipped:
        print(f"WARNING: {len(skipped)} older duplicate(s) have a user_category set — skipping them to preserve manual edits.")
        print("  You should manually merge these via the UI (copy user_category to the newer row, then delete the old).\n")

    if safe_to_delete:
        result = await conn.execute(
            "DELETE FROM transactions WHERE id = ANY($1::uuid[])",
            safe_to_delete,
        )
        deleted_count = int(result.split()[-1])
        print(f"Deleted {deleted_count} duplicate row(s). {len(skipped)} skipped (user_category present).")
    else:
        print("Nothing deleted (all duplicates had user_category set).")

    await conn.close()
    return 0 if not skipped else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fix", action="store_true", help="Delete older duplicate rows (keeps newest)")
    parser.add_argument("--db-url", default=os.environ.get("DATABASE_URL", "postgresql://finos:devpass@127.0.0.1:5432/finos").replace("+asyncpg", ""))
    args = parser.parse_args()

    code = asyncio.run(run(args.db_url, args.fix))
    sys.exit(code)


if __name__ == "__main__":
    main()
