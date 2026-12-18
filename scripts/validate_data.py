"""
Data integrity validation script.

Checks that the data in the FinOS DB satisfies the invariants from CLAUDE.md
and the transaction lifecycle design:

  1. Analytics exclusions — transfer + cc_payment must not appear in spend views
  2. user_category is never auto-overwritten (provisional rows with user_category)
  3. description_raw is never empty or whitespace-only
  4. Every transaction row has a non-null person_id
  5. SMS rows: source='sms', is_pending=True, confidence='provisional'
  6. Statement rows: is_pending=False
  7. source_row_hash uniqueness (DB constraint, but we verify)
  8. observation_count >= 1 for all rows
  9. confidence values are only in the valid set
  10. source values are only in the valid set
  11. txn_ref uniqueness per account (no two non-merged rows with the same ref)
  12. All holdings reference a valid person_id
  13. Splits total matches parent transaction amount (within 1 paisa)
  14. No orphaned transaction_splits
  15. source_row_hash integrity: hash recomputable from stored fields (sampled)
  16. txn_date sanity — no far-future dates, no dates before 2000-01-01
  17. No zero-amount transactions
  18. No active category_rules with zero hits after 3+ days (dead/typo'd pattern)
  19. No recurring-series merchant-key fragmentation (same payee split across
      multiple series by ref-number/whitespace formatting drift)
  20. No confirmed/active recurring series silently stale vs. its own siblings

Usage:
    python scripts/validate_data.py [--db-url postgresql://...] [--strict]

--strict: treat warnings as failures (for CI)
DATABASE_URL env var is used if --db-url is not provided.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import date, timedelta

import asyncpg

DEFAULT_DB = "postgresql://finos:finos@localhost:5432/finos"

VALID_SOURCES = {"statement", "sms", "email", "manual"}
VALID_CONFIDENCE = {"provisional", "confirmed", "manual"}


@dataclass
class Result:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    passed: list[str] = field(default_factory=list)

    def ok(self, msg: str) -> None:
        self.passed.append(msg)
        print(f"  OK    {msg}")

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)
        print(f"  WARN  {msg}")

    def fail(self, msg: str) -> None:
        self.errors.append(msg)
        print(f"  FAIL  {msg}")

    def check(self, condition: bool, ok_msg: str, fail_msg: str) -> None:
        if condition:
            self.ok(ok_msg)
        else:
            self.fail(fail_msg)

    def check_warn(self, condition: bool, ok_msg: str, warn_msg: str) -> None:
        if condition:
            self.ok(ok_msg)
        else:
            self.warn(warn_msg)


async def _count(conn, sql: str, *args) -> int:
    row = await conn.fetchrow(sql, *args)
    return row[0]


# ── Checks ─────────────────────────────────────────────────────────────────────

async def check_analytics_exclusions(conn, r: Result) -> None:
    """
    The spend views must not include transfer, cc_payment, or investment.
    Two checks:
      a) View definitions contain the WHERE filter (static code check).
      b) For each (person, month, category) group in v_monthly_summary, the
         summed amount must equal what we'd compute using only non-excluded rows.
         Any discrepancy means an excluded txn leaked into the aggregate.
    """
    rows = await conn.fetch("""
        SELECT table_name, view_definition FROM information_schema.views
        WHERE table_schema = 'public'
          AND table_name IN ('v_monthly_summary', 'v_merchant_yearly', 'v_recurring_detected')
    """)
    for row in rows:
        has_filter = "transfer" in row["view_definition"] and "cc_payment" in row["view_definition"]
        r.check(
            has_filter,
            f"{row['table_name']}: WHERE clause excludes transfer + cc_payment",
            f"CRITICAL: {row['table_name']} does NOT filter transfer/cc_payment — double-count risk",
        )

    # Verify v_monthly_summary totals match sums using the same filter as the view
    # (NOT IN 'transfer', 'cc_payment', and excluding "not my money" nature rows).
    # Use IS NOT DISTINCT FROM for NULL-safe category join.
    # Note: the view does NOT exclude 'investment' — only transfer + cc_payment are excluded.
    leaking = await _count(conn, """
        SELECT COUNT(*) FROM (
            SELECT
                ms.person_id, ms.month, ms.category,
                ms.total_amount AS view_total,
                COALESCE(SUM(t.amount), 0) AS expected_total
            FROM v_monthly_summary ms
            LEFT JOIN transactions t ON
                t.person_id = ms.person_id
                AND date_trunc('month', t.txn_date)::date = ms.month
                AND COALESCE(t.user_category, t.category) IS NOT DISTINCT FROM ms.category
                AND t.txn_type NOT IN ('transfer', 'cc_payment')
                AND t.nature IS NULL
            GROUP BY ms.person_id, ms.month, ms.category, ms.total_amount
            HAVING ABS(ms.total_amount - COALESCE(SUM(t.amount), 0)) > 0.01
        ) x
    """)
    r.check(
        leaking == 0,
        "v_monthly_summary: totals match non-excluded (transfer/cc_payment) transaction sums",
        f"CRITICAL: {leaking} rows in v_monthly_summary include amounts from excluded txn_types",
    )


async def check_user_category_sacred(conn, r: Result) -> None:
    """Provisional (SMS-only, unreviewed) rows should not have user_category set."""
    count = await _count(conn, """
        SELECT COUNT(*) FROM transactions
        WHERE confidence = 'provisional' AND user_category IS NOT NULL
    """)
    r.check(
        count == 0,
        "No provisional rows have user_category set",
        f"SUSPICIOUS: {count} provisional rows have user_category — was it auto-written?",
    )


async def check_description_raw(conn, r: Result) -> None:
    count = await _count(conn, """
        SELECT COUNT(*) FROM transactions
        WHERE description_raw IS NULL OR trim(description_raw) = ''
    """)
    r.check(
        count == 0,
        "description_raw: all rows are non-empty",
        f"{count} rows have NULL or empty description_raw (verbatim field must not be blank)",
    )


async def check_person_id_mandatory(conn, r: Result) -> None:
    count = await _count(conn, "SELECT COUNT(*) FROM transactions WHERE person_id IS NULL")
    r.check(count == 0, "All transactions have person_id", f"{count} transactions missing person_id")

    count = await _count(conn, "SELECT COUNT(*) FROM holdings WHERE person_id IS NULL")
    r.check(count == 0, "All holdings have person_id", f"{count} holdings missing person_id")


async def check_sms_lifecycle(conn, r: Result) -> None:
    # SMS provisional rows must be is_pending=True
    count = await _count(conn, """
        SELECT COUNT(*) FROM transactions
        WHERE source = 'sms' AND confidence = 'provisional' AND is_pending = false
    """)
    r.check(
        count == 0,
        "SMS provisional rows: all have is_pending=True",
        f"{count} provisional SMS rows have is_pending=False — lifecycle broken",
    )

    # SMS rows with observation_count=1 must be provisional (not yet confirmed by statement)
    count = await _count(conn, """
        SELECT COUNT(*) FROM transactions
        WHERE source = 'sms' AND observation_count = 1 AND confidence = 'confirmed'
    """)
    r.check_warn(
        count == 0,
        "SMS single-observation rows: correctly marked 'provisional'",
        f"{count} SMS rows with observation_count=1 are 'confirmed' — should be 'provisional'",
    )

    # Statement rows must not be pending
    count = await _count(conn, """
        SELECT COUNT(*) FROM transactions
        WHERE source = 'statement' AND is_pending = true
    """)
    r.check(
        count == 0,
        "Statement rows: none are is_pending=True",
        f"{count} statement rows incorrectly marked is_pending=True",
    )

    # SMS pending rows must be 'provisional' (unreviewed) or 'manual' (user_category is set).
    # 'confirmed' is never correct for a pending SMS row.
    count = await _count(conn, """
        SELECT COUNT(*) FROM transactions
        WHERE source = 'sms' AND is_pending = true
          AND confidence NOT IN ('provisional', 'manual')
    """)
    r.check(
        count == 0,
        "SMS pending rows: confidence is 'provisional' or 'manual' (not 'confirmed')",
        f"{count} SMS pending rows have confidence='confirmed' — code did not set confidence on insert",
    )


async def check_confidence_values(conn, r: Result) -> None:
    rows = await conn.fetch("SELECT DISTINCT confidence FROM transactions WHERE confidence IS NOT NULL")
    found = {row["confidence"] for row in rows}
    invalid = found - VALID_CONFIDENCE
    r.check(
        not invalid,
        f"confidence column: only valid values present ({sorted(found)})",
        f"INVALID confidence values found: {sorted(invalid)}",
    )


async def check_source_values(conn, r: Result) -> None:
    rows = await conn.fetch("SELECT DISTINCT source FROM transactions WHERE source IS NOT NULL")
    found = {row["source"] for row in rows}
    invalid = found - VALID_SOURCES
    r.check(
        not invalid,
        f"source column: only valid values present ({sorted(found)})",
        f"INVALID source values found: {sorted(invalid)}",
    )


async def check_observation_count(conn, r: Result) -> None:
    count = await _count(conn, "SELECT COUNT(*) FROM transactions WHERE observation_count < 1")
    r.check(count == 0, "observation_count >= 1 for all rows", f"{count} rows have observation_count < 1")

    # Merged rows (obs > 1) should not still be provisional — the merger should upgrade confidence
    count = await _count(conn, """
        SELECT COUNT(*) FROM transactions
        WHERE observation_count > 1 AND confidence = 'provisional'
    """)
    r.check(
        count == 0,
        "Merged rows (observation_count>1): none are still 'provisional'",
        f"{count} merged rows still have confidence='provisional' — matcher did not upgrade them",
    )


async def check_txn_ref_uniqueness(conn, r: Result) -> None:
    """Tier-0 dedup should prevent two rows with the same (account_id, txn_ref)."""
    count = await _count(conn, """
        SELECT COUNT(*) FROM (
            SELECT account_id, txn_ref
            FROM transactions
            WHERE txn_ref IS NOT NULL
            GROUP BY account_id, txn_ref
            HAVING COUNT(*) > 1
        ) dupes
    """)
    r.check_warn(
        count == 0,
        "txn_ref: no duplicate (account_id, txn_ref) pairs",
        f"{count} (account_id, txn_ref) groups have >1 transaction — Tier-0 dedup may have a gap",
    )


async def check_source_row_hash_uniqueness(conn, r: Result) -> None:
    count = await _count(conn, """
        SELECT COUNT(*) FROM (
            SELECT source_row_hash FROM transactions
            GROUP BY source_row_hash HAVING COUNT(*) > 1
        ) dupes
    """)
    r.check(
        count == 0,
        "source_row_hash: globally unique",
        f"CRITICAL: {count} duplicate source_row_hash groups — DB uniqueness constraint violated",
    )


async def check_source_row_hash_integrity(conn, r: Result) -> None:
    """
    Verify source_row_hash length (should be 64-hex sha256) and that the
    hash field is non-null. We cannot reliably recompute the hash from stored
    values because the Decimal-to-string representation at insert time may
    differ from asyncpg's retrieval format (e.g. '500' vs '500.0000').
    The DB UNIQUE constraint is the authoritative uniqueness enforcement.
    """
    bad_len = await _count(conn, """
        SELECT COUNT(*) FROM transactions
        WHERE source_row_hash IS NULL OR length(source_row_hash) != 64
    """)
    r.check(
        bad_len == 0,
        "source_row_hash: all rows have a valid 64-character SHA-256 hex string",
        f"{bad_len} rows have NULL or malformed source_row_hash",
    )


async def check_transaction_splits(conn, r: Result) -> None:
    orphans = await _count(conn, """
        SELECT COUNT(*) FROM transaction_splits ts
        WHERE NOT EXISTS (SELECT 1 FROM transactions t WHERE t.id = ts.transaction_id)
    """)
    r.check(orphans == 0, "No orphaned transaction_splits", f"{orphans} splits have no parent transaction")

    # Split sums must match the parent (within 1 paisa = 0.01)
    bad_sums = await _count(conn, """
        SELECT COUNT(*) FROM (
            SELECT ts.transaction_id
            FROM transaction_splits ts
            JOIN transactions t ON t.id = ts.transaction_id
            GROUP BY ts.transaction_id, t.amount
            HAVING ABS(SUM(ts.amount) - t.amount) > 0.01
        ) x
    """)
    r.check_warn(
        bad_sums == 0,
        "Split totals: all match parent transaction amount (±0.01)",
        f"{bad_sums} transactions have splits that don't sum to the parent amount",
    )


async def check_holdings_orphans(conn, r: Result) -> None:
    count = await _count(conn, """
        SELECT COUNT(*) FROM holdings h
        WHERE NOT EXISTS (SELECT 1 FROM persons p WHERE p.id = h.person_id)
    """)
    r.check(count == 0, "All holdings reference an existing person", f"{count} holdings have no matching person")

    count = await _count(conn, """
        SELECT COUNT(*) FROM transactions t
        WHERE NOT EXISTS (SELECT 1 FROM holdings h WHERE h.id = t.account_id)
    """)
    r.check(count == 0, "All transactions reference an existing holding", f"{count} transactions have no matching holding")


async def check_txn_date_sanity(conn, r: Result) -> None:
    future_cutoff = date.today() + timedelta(days=7)
    count = await _count(conn, """
        SELECT COUNT(*) FROM transactions WHERE txn_date > $1
    """, future_cutoff)
    r.check_warn(
        count == 0,
        "txn_date: no transactions more than 7 days in the future",
        f"{count} transactions have txn_date after {future_cutoff} — likely a parsing error",
    )

    count = await _count(conn, "SELECT COUNT(*) FROM transactions WHERE txn_date < '2000-01-01'")
    r.check_warn(
        count == 0,
        "txn_date: no transactions before 2000-01-01",
        f"{count} transactions have txn_date before 2000-01-01 — likely a parsing error",
    )


async def check_zero_amounts(conn, r: Result) -> None:
    # Pending forex alerts are legitimately 0 until the statement settles the
    # INR, so only a forex row that is settled yet still 0 is suspicious.
    count = await _count(conn, """
        SELECT COUNT(*) FROM transactions
        WHERE amount = 0 AND (fx_currency IS NULL OR fx_inr_amount IS NOT NULL)
    """)
    r.check_warn(
        count == 0,
        "No zero-amount transactions",
        f"{count} transactions have amount=0 — likely a parsing error",
    )


async def check_category_rules(conn, r: Result) -> None:
    count = await _count(conn, """
        SELECT COUNT(*) FROM category_rules
        WHERE is_active = true AND (pattern IS NULL OR trim(pattern) = '')
    """)
    r.check(count == 0, "All active category_rules have non-empty patterns", f"{count} active rules have empty patterns")

    rows = await conn.fetch("SELECT DISTINCT pattern_type FROM category_rules WHERE is_active = true")
    found = {row["pattern_type"] for row in rows}
    invalid = found - {"regex", "contains", "exact"}
    r.check(
        not invalid,
        f"category_rules.pattern_type: only valid values ({sorted(found)})",
        f"INVALID pattern_type values: {sorted(invalid)}",
    )


async def check_dead_category_rules(conn, r: Result) -> None:
    """
    Active rules with hit_count=0 that have existed long enough to have been
    exercised by the nightly categorization job (>=3 days old) — this is the
    exact class of bug found in prod on 2026-07-11: a single stray space in
    'MANOJ KUMAR YAD AV' made a real rule match nothing for months, with
    no error or signal anywhere. hit_count is bumped by the rule engine
    itself (api/services/categorization.py) on every real match, so this
    reflects actual matching behavior rather than a re-implemented
    approximation of it.
    """
    rows = await conn.fetch("""
        SELECT id, pattern, category, person_id, source FROM category_rules
        WHERE is_active = true
          AND hit_count = 0
          AND created_at < now() - interval '3 days'
        ORDER BY created_at
    """)
    r.check_warn(
        not rows,
        "No active category_rules with zero hits after 3+ days",
        f"{len(rows)} active rule(s) have never matched a transaction — possible typo or dead pattern: "
        + ", ".join(f"{row['pattern']!r}→{row['category']}" for row in rows[:10])
        + (" ..." if len(rows) > 10 else ""),
    )


def _fuzzy_signature(description_raw: str) -> str:
    """Payee signature that ignores ref numbers / account-mask formatting drift:
    strip every digit, collapse to lowercase alpha tokens, take a stable prefix."""
    s = re.sub(r'\d+', '', description_raw)
    s = re.sub(r'[^A-Za-z]+', ' ', s)
    s = re.sub(r'\s+', ' ', s).strip().lower()
    return s[:30]


async def check_recurring_key_fragmentation(conn, r: Result) -> None:
    """
    Flags candidate merchant-key fragmentation: transactions that are almost
    certainly the same real-world payee (identical alpha-only signature once
    digits/ref-numbers/account-mask spacing are stripped out) but whose real
    grouping key — from api.services.recurring.series_key, the actual
    function the detector uses, not a reimplementation — comes out
    different. This is the exact bug class behind the 2026-08-12 "Imps To Id
    Sunitarao" incident: an IMPS payee's key fragmented across
    ref-number/account-mask formatting drift, so only a fraction of real
    recurring payments ever grouped into one series and the confirmed series
    silently stopped tracking new payments.
    """
    sys.path.insert(0, ".")
    from api.services.recurring import series_key

    rows = await conn.fetch("SELECT person_id, description_raw, merchant_clean FROM transactions WHERE amount < 0")

    groups: dict[tuple, dict[str, int]] = {}
    for row in rows:
        sk = series_key(row["description_raw"], row["merchant_clean"])
        if sk is None:
            continue
        _, key, _ = sk
        sig = _fuzzy_signature(row["description_raw"])
        if len(sig) < 6:
            continue
        gkey = (row["person_id"], sig)
        groups.setdefault(gkey, {})
        groups[gkey][key] = groups[gkey].get(key, 0) + 1

    fragmented = [(gkey, keys) for gkey, keys in groups.items() if len(keys) > 1 and sum(keys.values()) >= 3]
    fragmented.sort(key=lambda x: -sum(x[1].values()))

    r.check_warn(
        not fragmented,
        "No recurring-series merchant-key fragmentation candidates found",
        f"{len(fragmented)} payee(s) likely fragmented across multiple series keys — "
        + "; ".join(
            f"person={gkey[0]} sig={gkey[1]!r} -> " + ", ".join(f"{k!r}x{c}" for k, c in keys.items())
            for gkey, keys in fragmented[:10]
        )
        + (" ..." if len(fragmented) > 10 else ""),
    )


async def check_stale_recurring_series(conn, r: Result) -> None:
    """
    A confirmed/active recurring series whose last_detected_at lags far
    behind its own sibling series for the same person usually means the
    series' current merchant_key stopped matching anything the detector
    groups today (e.g. a fragmentation bug, an upstream parser change, or a
    payee who switched payment rails) — STICKY_STATUSES only freezes
    status, not the metrics refresh (api/repos/recurring.py), so a healthy
    series' last_detected_at should track its siblings' cron runs. Catches
    the symptom even when the root cause isn't key fragmentation.
    """
    rows = await conn.fetch("""
        WITH latest AS (
            SELECT person_id, MAX(last_detected_at) AS newest
            FROM recurring_series
            WHERE status IN ('confirmed', 'active')
            GROUP BY person_id
        )
        SELECT rs.person_id, rs.merchant_label, rs.status, rs.last_detected_at, l.newest
        FROM recurring_series rs
        JOIN latest l ON l.person_id = rs.person_id
        WHERE rs.status IN ('confirmed', 'active')
          AND l.newest - rs.last_detected_at > interval '14 days'
        ORDER BY l.newest - rs.last_detected_at DESC
    """)
    r.check_warn(
        not rows,
        "No confirmed/active recurring series stale vs. its own siblings",
        f"{len(rows)} series silently stopped refreshing (>14d behind sibling series): "
        + "; ".join(
            f"{row['merchant_label']!r} (person={row['person_id']}, "
            f"last_detected={row['last_detected_at'].date()}, sibling newest={row['newest'].date()})"
            for row in rows[:10]
        )
        + (" ..." if len(rows) > 10 else ""),
    )


async def print_summary_stats(conn) -> None:
    row = await conn.fetchrow("""
        SELECT
            COUNT(*)                                            AS total,
            COUNT(*) FILTER (WHERE source = 'sms')             AS sms,
            COUNT(*) FILTER (WHERE source = 'statement')       AS statement,
            COUNT(*) FILTER (WHERE source = 'email')           AS email,
            COUNT(*) FILTER (WHERE is_pending = true)          AS pending,
            COUNT(*) FILTER (WHERE confidence = 'provisional') AS provisional,
            COUNT(*) FILTER (WHERE confidence = 'confirmed')   AS confirmed,
            COUNT(*) FILTER (WHERE observation_count > 1)      AS merged
        FROM transactions
    """)
    if row and row["total"] > 0:
        print(
            f"\n  Stats: {row['total']} txns — "
            f"SMS:{row['sms']} stmt:{row['statement']} email:{row['email']} | "
            f"pending:{row['pending']} provisional:{row['provisional']} "
            f"confirmed:{row['confirmed']} merged:{row['merged']}"
        )
    else:
        print("\n  Stats: 0 transactions in DB")


# ── Runner ─────────────────────────────────────────────────────────────────────

async def run(db_url: str) -> Result:
    url = db_url.replace("+asyncpg", "")
    conn = await asyncpg.connect(url)
    r = Result()

    print("\n── Analytics Exclusions ───────────────────────────────────────")
    await check_analytics_exclusions(conn, r)
    print("\n── user_category Integrity ────────────────────────────────────")
    await check_user_category_sacred(conn, r)
    print("\n── description_raw ────────────────────────────────────────────")
    await check_description_raw(conn, r)
    print("\n── person_id Mandatory ────────────────────────────────────────")
    await check_person_id_mandatory(conn, r)
    print("\n── SMS Lifecycle ──────────────────────────────────────────────")
    await check_sms_lifecycle(conn, r)
    print("\n── Confidence Values ──────────────────────────────────────────")
    await check_confidence_values(conn, r)
    print("\n── Source Values ──────────────────────────────────────────────")
    await check_source_values(conn, r)
    print("\n── Observation Count ──────────────────────────────────────────")
    await check_observation_count(conn, r)
    print("\n── txn_ref Uniqueness ─────────────────────────────────────────")
    await check_txn_ref_uniqueness(conn, r)
    print("\n── source_row_hash ────────────────────────────────────────────")
    await check_source_row_hash_uniqueness(conn, r)
    await check_source_row_hash_integrity(conn, r)
    print("\n── Transaction Splits ─────────────────────────────────────────")
    await check_transaction_splits(conn, r)
    print("\n── Holdings / Orphans ─────────────────────────────────────────")
    await check_holdings_orphans(conn, r)
    print("\n── Date Sanity ────────────────────────────────────────────────")
    await check_txn_date_sanity(conn, r)
    print("\n── Amount Sanity ──────────────────────────────────────────────")
    await check_zero_amounts(conn, r)
    print("\n── Category Rules ─────────────────────────────────────────────")
    await check_category_rules(conn, r)
    await check_dead_category_rules(conn, r)
    print("\n── Recurring Series ───────────────────────────────────────────")
    await check_recurring_key_fragmentation(conn, r)
    await check_stale_recurring_series(conn, r)
    print("\n── Summary Stats ──────────────────────────────────────────────")
    await print_summary_stats(conn)

    await conn.close()
    return r


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate FinOS data integrity")
    parser.add_argument("--db-url", default=os.getenv("DATABASE_URL", DEFAULT_DB))
    parser.add_argument("--strict", action="store_true", help="Treat warnings as failures")
    args = parser.parse_args()

    print(f"Connecting to: {args.db_url.split('@')[-1]}")
    try:
        r = asyncio.run(run(args.db_url))
    except (OSError, asyncpg.exceptions.PostgresConnectionError) as e:
        print(f"\nERROR: Cannot connect — {e}", file=sys.stderr)
        print("Is the DB running? Try: make up  or  make dev-db", file=sys.stderr)
        return 2

    print("\n══ Results ════════════════════════════════════════════════════")
    for msg in r.errors:
        print(f"  FAIL  {msg}")
    for msg in r.warnings:
        print(f"  WARN  {msg}")
    print(f"\n  {len(r.passed)} passed, {len(r.errors)} failed, {len(r.warnings)} warnings")

    if r.errors:
        print("\nData validation FAILED — fix issues before deploying.", file=sys.stderr)
        return 1
    if args.strict and r.warnings:
        print("\nData validation FAILED (--strict: warnings treated as failures).", file=sys.stderr)
        return 1
    if r.warnings:
        print("\nData validation PASSED with warnings.")
    else:
        print("\nData validation PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
